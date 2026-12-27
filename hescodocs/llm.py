"""One way to ask an AI for structured data, whichever company it comes from.

    scan   reads photos       -> Gemini (GPT if there is no Gemini key)
    write  drafts and edits   -> GPT    (Gemini if there is no OpenAI key)
"""
from __future__ import annotations

import base64
import json
import re
import time
from typing import List, Tuple, Type

from pydantic import BaseModel, ValidationError

from . import config

FALLBACK_MODELS = ["gpt-6.2-sol", "gpt-6.3-astra", "gpt-6.1-terra"]


class AIError(RuntimeError):
    """A message that can be shown to the user as it is."""


def provider(job: str) -> str:
    """'openai' / 'gemini' for 'scan' or 'write'; '' when no key is set."""
    have = {"openai": bool(config.get("openai_key")), "gemini": bool(config.get("gemini_key"))}
    order = ("gemini", "openai") if job == "scan" else ("openai", "gemini")
    return next((p for p in order if have[p]), "")


def ask(job: str, prompt: str, schema: Type[BaseModel], images: List[Tuple[bytes, str]] = (),
        system: str = ""):
    """-> instance of schema. Raises AIError with a plain message."""
    p = provider(job)
    if not p:
        raise AIError("No AI key is set. Add an OpenAI or Gemini key on the Settings page.")
    return (_openai if p == "openai" else _gemini)(prompt, schema, images, system)


# ---------------------------------------------------------------- OpenAI
def strict_schema(model: Type[BaseModel]) -> dict:
    """JSON schema in the form OpenAI's strict mode accepts: every field required, nothing extra,
    no defaults, no text next to a $ref."""
    def fix(node):
        if isinstance(node, list):
            return [fix(x) for x in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return {"$ref": node["$ref"]}
        node = {k: ({n: fix(x) for n, x in v.items()} if k in ("properties", "$defs") else fix(v))
                for k, v in node.items() if k not in ("default", "title")}
        if node.get("type") == "object" or "properties" in node:
            node["required"] = list(node.get("properties", {}))
            node["additionalProperties"] = False
        return node
    return fix(model.model_json_schema())


def _openai(prompt, schema, images, system):
    import openai
    client = openai.OpenAI(api_key=config.get("openai_key"), timeout=180, max_retries=3)
    content = []
    for blob, mime in images:
        url = f"data:{mime};base64,{base64.b64encode(blob).decode()}"
        content.append({"type": "input_file", "filename": "page.pdf", "file_data": url} if mime == "application/pdf"
                       else {"type": "input_image", "image_url": url, "detail": "high"})
    content.append({"type": "input_text", "text": prompt})
    wanted = config.get("openai_model")
    models = [wanted, *(m for m in FALLBACK_MODELS if m != wanted)]
    for n, model in enumerate(models):
        try:
            resp = client.responses.create(
                model=model, input=[{"role": "user", "content": content}], instructions=system or None, store=False,
                text={"format": {"type": "json_schema", "name": schema.__name__.strip("_"), "strict": True,
                                 "schema": strict_schema(schema)}})
            break
        except openai.AuthenticationError as e:
            raise AIError("OpenAI did not accept the key. Check it on the Settings page.") from e
        except openai.NotFoundError as e:
            if n == len(models) - 1:
                raise AIError(f"The model “{wanted}” is not available to this key. Choose another one on the "
                              "Settings page.") from e
        except openai.RateLimitError as e:
            if "quota" in str(e).lower() or "billing" in str(e).lower():
                raise AIError("The OpenAI account has no credit left. Add credit at platform.openai.com.") from e
            raise AIError("OpenAI is busy. Wait a minute and try again.") from e
        except openai.APITimeoutError as e:
            raise AIError("The AI took too long to answer. Please try again.") from e
        except openai.APIConnectionError as e:
            raise AIError("OpenAI could not be reached. Check the internet connection.") from e
        except openai.APIStatusError as e:
            raise AIError(f"OpenAI reported an error: {str(e)[:200]}") from e
    text = resp.output_text
    if not text:
        raise AIError("The AI did not answer this request. Please word it differently.")
    return _parse(schema, text)


def _parse(schema, text):
    try:
        return schema.model_validate(json.loads(text))
    except (ValueError, ValidationError) as e:
        raise AIError("The AI’s answer was incomplete. Please try again.") from e


# ---------------------------------------------------------------- Gemini
def _gemini(prompt, schema, images, system):
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=config.get("gemini_key"))
    contents = [types.Part.from_bytes(data=b, mime_type=m) for b, m in images] + [prompt]
    use_schema = True
    for attempt in range(4):
        conf = types.GenerateContentConfig(response_mime_type="application/json", temperature=0.2,
                                           system_instruction=system or None,
                                           response_schema=schema if use_schema else None)
        try:
            resp = client.models.generate_content(model=config.get("gemini_model"), contents=contents, config=conf)
        except Exception as e:
            code = getattr(e, "code", None)
            if use_schema and "schema" in str(e).lower():
                use_schema = False        # some models reject complex schemas: ask for plain JSON
                prompt_schema = json.dumps(strict_schema(schema))
                contents = contents + [f"Return JSON that follows this schema:\n{prompt_schema}"]
            elif code in (429, 500, 503) and attempt < 3:
                time.sleep(2 * 2 ** attempt)
            elif code == 429:
                raise AIError("The free Gemini limit is used up for now. Wait a minute, or until tomorrow.") from e
            elif code in (400, 401, 403) and "key" in str(e).lower():
                raise AIError("Gemini did not accept the key. Check it on the Settings page.") from e
            elif code == 404:
                raise AIError(f"The model “{config.get('gemini_model')}” is not available. Choose another one on "
                              "the Settings page.") from e
            else:
                raise AIError(f"Gemini reported an error: {str(e)[:200]}") from e
            continue
        if not resp.text:
            raise AIError("Gemini could not read this. Try a clearer photo.")
        return _parse(schema, resp.text)
    raise AIError("Gemini is busy. Please try again.")


def list_models(which: str) -> List[str]:
    """Models this key can use, for the Settings page."""
    try:
        if which == "openai":
            import openai
            names = [m.id for m in openai.OpenAI(api_key=config.get("openai_key"), timeout=30).models.list()]
            return sorted((n for n in names if re.match(r"gpt-\d", n) and not re.search(
                r"audio|image|realtime|transcribe|tts|search|codex|instruct", n)), reverse=True)
        from google import genai
        names = [m.name.replace("models/", "") for m in genai.Client(api_key=config.get("gemini_key")).models.list()
                 if "generateContent" in (getattr(m, "supported_actions", None) or [])]
        return sorted(n for n in names if "gemini" in n and not re.search(r"tts|image|embedding|audio|live", n))
    except Exception as e:
        raise AIError("The key was not accepted or the service could not be reached.") from e
