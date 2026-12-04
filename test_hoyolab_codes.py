"""Self-check for HoYoLab code parsing. Run: python test_hoyolab_codes.py"""
import os
import tempfile

tmp = tempfile.mkdtemp()
os.environ["CONFIG_PATH"] = os.path.join(tmp, "config.json")
os.environ["CODES_PATH"] = os.path.join(tmp, "sent_codes.json")

import app  # noqa: E402

sample = {"retcode": 0, "data": {"modules": [
    {"module_type": 1, "exchange_group": None},
    {"module_type": 7, "exchange_group": {"bonuses": [
        {"exchange_code": "PTPLLIVE1", "code_status": "ON"},
        {"exchange_code": "PTPLOLD", "code_status": "OFF"},
        {"exchange_code": "", "code_status": "ON"},
    ]}},
]}}
assert app.parse_hoyolab_codes(sample) == [{"code": "PTPLLIVE1", "rewards": []}]
assert app.parse_hoyolab_codes({"data": None}) == []
assert "planet" in app.GAMES_DATA and app.sent_codes.get("planet") == []
assert app.GAMES_DATA["planet"]["api_slug"] == "petitplanet"
assert app.CODES_API_BASES == ["https://api.ennead.cc/mihoyo", "https://api.satrawi.com/hoyolab"]
print("ok")
