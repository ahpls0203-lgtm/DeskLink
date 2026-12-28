"""仅初次绑定及主动重绑时访问米家，沿用已验证的扫码客户端。"""
import json, logging, pathlib, sys
logging.disable(logging.CRITICAL)
root = pathlib.Path(__file__).resolve().parent / "charger"
sys.path[:0] = [str(root / "src"), str(root)]
from cuktech_ble import CuktechBLEController, mac_str_to_bytes
from cuktech_ble.protocol import UUID_FE95
from state_protocol_v2 import decode_port
from bleak import BleakScanner

def show(title, text):
    print(json.dumps([title, text], ensure_ascii=False), flush=True)

class Notice(Exception):
    pass

def login():
    from pairing import login as pair
    return pair()
