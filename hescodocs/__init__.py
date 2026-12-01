from .models import Noting, LabourReceipt, HandReceipt  # noqa: F401
from .noting import build_noting  # noqa: F401
from .labour_receipt import build_labour_receipt  # noqa: F401
from .hand_receipt import build_hand_receipt  # noqa: F401

DOC_TYPES = {
    "noting": ("Noting Sheet", Noting, build_noting),
    "labour": ("Labour Payment Hand Receipt", LabourReceipt, build_labour_receipt),
    "voucher": ("HESCO Hand Receipt (Voucher)", HandReceipt, build_hand_receipt),
}
