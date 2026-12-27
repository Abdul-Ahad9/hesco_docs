"""Everything the page shows that is worked out, not typed: totals, clause, authority, signatures, checks."""
from __future__ import annotations

from . import DOC_TYPES, library, powers, wording
from .money import amount_in_words, fmt, to_number


def rs(x) -> str:
    return "Full Powers" if x == powers.FULL else f"Rs. {x:,.0f}"


def compute(kind: str, data: dict, doc_id: str = "") -> dict:
    m = DOC_TYPES[kind][1].model_validate(data)
    out = {"total": m.total, "total_text": fmt(m.total), "words": amount_in_words(m.total), "powers": []}
    if kind == "noting":
        book, parts = powers.load_book(), m.clause_parts()
        r = powers.resolve(book, parts, m.authority, m.register_id, m.total)
        auto = book.competent_all(parts, m.register_id)
        out.update(
            tokens={"AMOUNT": f"Rs. {fmt(m.total)} ({amount_in_words(m.total)})",
                    "AMOUNT_SHORT": f"Rs. {fmt(m.total)} only", "CLAUSE": r["clause"], "NATURE": r["nature"],
                    "AUTHORITY": r["authority"]},
            accord=r["accord"], many=r["many"], auto=auto.title if auto else "",
            chain=m.signatories or powers.signature_chain(book, parts, m.authority, m.register_id) or [],
            powers=_powers(m, book, parts, auto))
        checks = wording.check_noting(m)
        if doc_id and any(e["id"] == m.register_id and e.get("approved") for e in powers.load_register()):
            checks.insert(0, "This noting is marked as approved in the register. If you change and save it, the "
                             "register takes over the new amount.")
    elif kind == "labour":
        out.update(table=m.has_table, rows=[{"quantity": r.quantity_text, "amount": r.amount} for r in m.rows])
        checks = wording.check_labour(m)
    else:
        approved = {e["id"]: to_number(e.get("amount")) for e in powers.load_register()}
        checks = wording.check_voucher(m, library.claimed_bills(exclude_id=doc_id), approved)
    return {**out, "checks": checks}


def _powers(m, book, parts, auto) -> list:
    """[{level, text}] about the clause(s) and the approving authority."""
    out, rid = [], m.register_id

    def say(level, text):
        out.append({"level": level, "text": text})
    if not parts:
        say("warn", "Choose the clause. Until then the clause and the authority print as ____.")
        return out
    unknown = [c for c, _ in parts if not book.get(c)]
    if unknown:
        say("warn", f"Clause {', '.join(unknown)} is not in the Book of Financial Powers, so the authority can’t be "
                    "worked out.")
        return out
    for c in m.clauses:
        if c not in dict(parts):
            say("warn", f"No item falls under clause {c}, so it is left out of the noting.")
    if m.authority:
        title = book.auth(m.authority).title if book.auth(m.authority) else m.authority
        bad = [(c, a) for c, a in parts if not book.can_approve(c, m.authority, a, rid)]
        for c, a in bad:
            say("bad", f"{title} cannot approve Rs. {fmt(a)} under clause {c} "
                       f"(limit: {book.get(c).limit_text(m.authority)}).")
        if not bad and auto and auto.id != m.authority:
            say("info", f"{auto.title}, a lower authority, could already approve this noting.")
        elif not bad:
            say("good", f"{title} may approve this amount.")
    elif auto:
        say("good", f"{auto.title} is the lowest authority competent for Rs. {fmt(m.total)}.")
    else:
        for c, a in parts:
            if book.competent(c, a, rid) is None:
                say("bad", f"None of the listed authorities can approve Rs. {fmt(a)} under clause {c}.")
    for c, a in parts:
        clause = book.get(c)
        for w in book.authorities:
            left, lim = powers.yearly_left(clause, w.id, rid), clause.limits.get(w.id)
            if left is not None and lim is not None and left < a <= lim:
                say("warn", f"{w.title}: only {rs(max(left, 0))} is left of the yearly limit of "
                            f"{rs(clause.yearly_limits[w.id])} under clause {c}.")
        if clause.yearly_budget is not None:
            left = clause.yearly_budget - powers.used_budget(c, exclude_id=rid)
            say("bad" if a > left else "info", f"Clause {c}: {rs(max(left, 0))} left of the yearly budget of "
                                               f"{rs(clause.yearly_budget)}.")
        if clause.note:
            say("note", f"Book note, clause {c}: {clause.note}")
    return out
