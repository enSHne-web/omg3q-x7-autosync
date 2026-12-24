import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import struct
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MASTER_BIN = BASE_DIR / "x7_master.bin"
DICT_GZ = BASE_DIR / "vietsub_dict.tsv.gz"

HF_REPO = os.environ.get("HF_REPO", "hoang213/X7-OMG3Q-VietSub")
HF_MANIFEST_URL = f"https://huggingface.co/datasets/{HF_REPO}/resolve/main/manifest.json"
X7_GETVERSION_URL = "https://mapisg2.zuiyouxi.com/phone/getversion"
X7_SIGN_SECRET = "9c98948d313ccdAE962e@#@_Sec"
X7_PKG_VERSION = "1.4.2350"
DEFAULT_LAST_VERSION = "1.4.4200"

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
PROP_LINE_RE = re.compile(r'(m\["([^"]+)"\]\s*=\s*")((?:[^"\\]|\\.)*)(")')
LUA_LIT_RE = re.compile(r'(?<!\[)"([^"\\\r\n]{1,500})"')
LUA_SQ_RE = re.compile(r"(?<!\[)'([^'\\\r\n]{1,500})'")
ASSET_EXT_RE = re.compile(r"\.(?:png|jpg|jpeg|webp|plist|pb|json|exportjson|csb|fnt|ttf|mp3|wav|ogg|lua|db)$", re.I)
SKIP_LUA_SUBSTR = ("MainTestScene.lua", "advConsole", "TestScene", "_Test.lua", "Debug", "Logger.lua")
SKIP_LUA_LINE_CALLS = ("Logger.", "print(", "cclog(", "CCLuaLog(", "assert(", "error(")

OMG_TERMS = [
    ("[法术]", "[Pháp Thuật]"),
    ("[物理]", "[Vật Lý]"),
    ("对敌方单体造成", "Gây cho 1 kẻ địch "),
    ("对敌方横排造成", "Gây cho hàng ngang địch "),
    ("对敌方竖排造成", "Gây cho hàng dọc địch "),
    ("对敌方全体造成", "Gây cho toàn thể địch "),
    ("对敌方随机", "Lên ngẫu nhiên phe địch "),
    ("对自身", "cho bản thân "),
    ("对友方全体", "cho toàn phe ta "),
    ("攻击的伤害", "% tấn công sát thương"),
    ("无法释放怒气技能", "không thể dùng kỹ năng nộ khí"),
    ("无法回复怒气", "không thể hồi nộ khí"),
    ("无法行动", "không thể hành động"),
    ("概率", "xác suất "),
    ("附加", "kèm "),
    ("持续", "duy trì "),
    ("回合", " hiệp"),
    ("怒气技能", "kỹ năng nộ khí"),
    ("触发天赋技能", "kích hoạt kỹ năng thiên phú"),
    ("天赋技能", "kỹ năng thiên phú"),
    ("怒气", "nộ khí"),
    ("状态下", "ở trạng thái "),
    ("造成", "gây "),
    ("恢复", "hồi phục "),
    ("回复", "hồi "),
    ("提升", "tăng "),
    ("增加", "tăng "),
    ("降低", "giảm "),
    ("减少", "giảm "),
    ("免疫", "miễn dịch "),
    ("驱散", "giải trừ "),
    ("护盾", "khiên "),
    ("治疗", "trị liệu "),
    ("暴击率", "tỷ lệ bạo kích"),
    ("暴击", "bạo kích"),
    ("格挡", "đỡ đòn"),
    ("闪避", "né tránh"),
    ("命中", "chính xác"),
    ("免伤", "miễn thương"),
    ("增伤", "tăng sát thương"),
    ("伤害", "sát thương"),
    ("攻击", "tấn công"),
    ("物防", "vật phòng"),
    ("法防", "pháp phòng"),
    ("防御", "phòng thủ"),
    ("生命", "HP"),
    ("眩晕", "Choáng"),
    ("冰冻", "Đóng Băng"),
    ("灼烧", "Thiêu Đốt"),
    ("中毒", "Trúng Độc"),
    ("沉默", "Câm Lặng"),
    ("封魂", "Phong Hồn"),
    ("麻痹", "Tê Liệt"),
    ("流血", "Chảy Máu"),
    ("释放", "thi triển "),
    ("触发", "kích hoạt "),
    ("普攻", "đánh thường"),
    ("怒攻", "nộ công"),
    ("每次", "mỗi lần "),
    ("自身", "bản thân"),
    ("友方", "phe ta"),
    ("敌方", "phe địch"),
    ("目标", "mục tiêu"),
    ("获得", "nhận "),
    ("消耗", "tiêu hao "),
    ("解锁", "mở khóa "),
    ("激活", "kích hoạt "),
    ("前往", "Đi đến"),
    ("领取", "Nhận"),
    ("确定", "Xác nhận"),
    ("取消", "Hủy"),
    ("，", "; "),
    ("。", "."),
    ("（", " ("),
    ("）", ")"),
    ("：", ": "),
]


class MasterCrypto:
    def __init__(self, master_bin: Path):
        raw = master_bin.read_bytes()
        ints = struct.unpack("<160I", raw)
        m = list(ints[:128])
        primes = [p for p in ints[128:] if 0 < p < 128]
        fib = [1, 2, 3, 5, 8, 13, 21, 34, 55, 89]
        self.tables = {
            0: m[:32],
            1: m[95:127],
            2: [m[1 + 2 * k] for k in range(32)],
            3: [m[2 * k] for k in range(32)],
            4: [m[f] for f in fib],
            5: [m[p] for p in primes[:32]],
            6: [x for x in m if x % 2 == 1][:32],
            7: [x for x in m if x % 2 == 0][:32],
            8: [m[127 - 2 * k] for k in range(32)],
            9: [m[126 - 2 * k] for k in range(32)],
            10: [m[i] for i in range(127, 0, -1) if m[i] % 2 == 1][:32],
            11: [m[i] for i in range(127, 0, -1) if m[i] % 2 == 0][:32],
            12: [(m[2 * k] - m[2 * k + 1]) & 0xFF for k in range(32)],
            13: [(m[1 + 2 * k] - m[2 + 2 * k]) & 0xFF for k in range(32)],
            14: [(m[2 * k] + m[2 * k + 1]) & 0xFF for k in range(32)],
            15: [(m[1 + 2 * k] + m[2 + 2 * k]) & 0xFF for k in range(32)],
        }

    def xor_even(self, data: bytes, idx: int) -> bytes:
        tbl = self.tables[idx]
        buf = bytearray(data)
        w1 = len(buf)
        w6 = len(tbl)
        w8 = w1 % w6
        for i in range(0, w1, 2):
            buf[i] ^= tbl[(i + w8) % w6] & 0xFF
        return bytes(buf)

    def decrypt_bytes(self, raw: bytes) -> tuple[bytes, bytes | None]:
        if len(raw) < 32 or raw[:4] != b"\xfe\xfe\xfe\xfe":
            return raw, None
        hdr = raw[:32]
        return self.xor_even(raw[32:], hdr[9]), hdr

    def encrypt_bytes(self, plain: bytes, hdr: bytes) -> bytes:
        payload = self.xor_even(plain, hdr[9])
        new_hdr = bytearray(hdr)
        struct.pack_into("<I", new_hdr, 4, len(payload))
        return bytes(new_hdr) + payload

    def decrypt_hex(self, hex_str: str) -> tuple[str, bytes | None]:
        raw = bytes.fromhex(hex_str)
        dec, hdr = self.decrypt_bytes(raw)
        return dec.decode("utf-8", errors="replace"), hdr

    def encrypt_hex(self, plain_str: str, hdr: bytes) -> str:
        return self.encrypt_bytes(plain_str.encode("utf-8"), hdr).hex().upper()


def load_dict() -> dict[str, str]:
    d: dict[str, str] = {}
    with gzip.open(DICT_GZ, "rt", encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\r\n")
            if "\t" in line:
                k, v = line.split("\t", 1)
                d[k] = v
    return d


def translate_text(cn: str, glossary: dict[str, str], allow_draft: bool = True) -> str:
    if not CJK_RE.search(cn):
        return cn
    v = glossary.get(cn) or glossary.get(cn.strip())
    if v and not CJK_RE.search(v):
        return v
    if not allow_draft:
        return cn
    out = cn
    for k, rep in OMG_TERMS:
        if k in out:
            out = out.replace(k, rep)
    return re.sub(r" +", " ", out).strip()


def is_clean_ui_utf8(s: str) -> bool:
    if not s or "\ufffd" in s:
        return False
    for ch in s:
        o = ord(ch)
        if (o < 0x20 and ch not in ("\n", "\r", "\t")) or o == 0x7F:
            return False
    return True


def is_asset_path(s: str) -> bool:
    st = s.strip()
    return bool(ASSET_EXT_RE.search(st) or ":\\" in st or "EditorDefaultRes" in st or "GUI/" in st or "res/" in st)


def patch_pb_bytes(data: bytes, glossary: dict[str, str]) -> bytes | None:
    """Walk protobuf wire format recursively and translate ONLY clean UTF-8 UI strings (never floats or asset paths)."""
    out = bytearray()
    i = 0
    changed = False
    n = len(data)
    while i < n:
        tag_start = i
        tag = 0
        shift = 0
        while i < n:
            b = data[i]
            i += 1
            tag |= (b & 0x7F) << shift
            if not (b & 0x80):
                break
            shift += 7
            if shift > 63:
                return None
        wt = tag & 7
        if wt == 0:
            while i < n and (data[i] & 0x80):
                i += 1
            if i >= n:
                return None
            i += 1
            out.extend(data[tag_start:i])
        elif wt == 1:
            if i + 8 > n:
                return None
            i += 8
            out.extend(data[tag_start:i])
        elif wt == 5:
            if i + 4 > n:
                return None
            i += 4
            out.extend(data[tag_start:i])
        elif wt == 2:
            length = 0
            shift = 0
            while i < n:
                b = data[i]
                i += 1
                length |= (b & 0x7F) << shift
                if not (b & 0x80):
                    break
                shift += 7
                if shift > 35:
                    return None
            if i + length > n:
                return None
            payload = data[i : i + length]
            i += length
            sub = patch_pb_bytes(payload, glossary)
            if sub is not None:
                payload = sub
                changed = True
            else:
                try:
                    s = payload.decode("utf-8")
                    if is_clean_ui_utf8(s) and not is_asset_path(s) and CJK_RE.search(s):
                        tr = translate_text(s, glossary, allow_draft=True)
                        if tr != s and is_clean_ui_utf8(tr):
                            payload = tr.encode("utf-8")
                            changed = True
                except UnicodeDecodeError:
                    pass
            # Write tag + varint len + payload
            t = tag
            while True:
                tb = t & 0x7F
                t >>= 7
                out.append(tb | (0x80 if t else 0))
                if not t:
                    break
            l = len(payload)
            while True:
                lb = l & 0x7F
                l >>= 7
                out.append(lb | (0x80 if l else 0))
                if not l:
                    break
            out.extend(payload)
        else:
            return None
    return bytes(out) if changed else None


_STRUCT_TOK_RE = re.compile(r"(\\\~|\||<[^>]*>|@)")


def translate_structured_db_cell(cell: str, glossary: dict[str, str]) -> str | None:
    """Translate CJK inside structured cells (containing '|', '\\~', or '<...>') without altering delimiters."""
    if not CJK_RE.search(cell):
        return None
    tokens = _STRUCT_TOK_RE.split(cell)
    changed = False
    out = []
    for tok in tokens:
        if not tok:
            continue
        if tok in ("\\~", "|", "@") or (tok.startswith("<") and tok.endswith(">")):
            out.append(tok)
            continue
        if CJK_RE.search(tok):
            sub_parts = tok.split("~") if "~" in tok else [tok]
            new_subs = []
            for sp in sub_parts:
                if CJK_RE.search(sp):
                    tr = translate_text(sp, glossary, allow_draft=True)
                    tr = tr.replace(",", ";").replace("\r", " ").replace("\n", " ").replace("|", "/").replace("~", "")
                    if tr and tr != sp and sp.count("%") == tr.count("%"):
                        new_subs.append(tr)
                        changed = True
                        continue
                new_subs.append(sp)
            out.append("~".join(new_subs))
        else:
            out.append(tok)
    if not changed:
        return None
    res = "".join(out)
    if res.count("|") != cell.count("|") or res.replace("\\~", "").count("~") != cell.replace("\\~", "").count("~"):
        return None
    if cell.count("%") != res.count("%"):
        return None
    return res


def sanitize_db_cell(orig: str, tr: str) -> str | None:
    if not tr or tr == orig:
        return None
    tr = tr.replace(",", ";").replace("\r", " ").replace("\n", " ")
    if "|" in tr or "~" in tr.replace("\\~", ""):
        return None
    if orig.count("%") != tr.count("%"):
        return None
    return tr


def is_safe_lua_literal(orig: str, tr: str) -> bool:
    if not tr or tr == orig:
        return False
    if '"' in tr or "\\" in tr or "\n" in tr or "\r" in tr:
        return False
    if orig.count("%") != tr.count("%"):
        return False
    return True


def patch_extracted_resources(res_dir: Path, crypto: MasterCrypto, glossary: dict[str, str]) -> int:
    patched = 0
    for fp in res_dir.rglob("*"):
        if not fp.is_file():
            continue
        rel = fp.relative_to(res_dir).as_posix()
        low = rel.lower()

        if low.endswith(".db"):
            raw = fp.read_bytes()
            if not raw.startswith(b"SQLite format 3"):
                continue
            orig_backup = raw
            conn = sqlite3.connect(str(fp))
            db_changed = False
            db_failed = False
            try:
                tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() if not r[0].startswith("index_") and r[0] not in ("android_metadata", "sqlite_sequence")]
                for tbl in tables:
                    cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()]
                    if len(cols) < 2:
                        continue
                    pk_col = cols[0]
                    for row in conn.execute(f'SELECT * FROM "{tbl}"').fetchall():
                        pk = row[0]
                        if pk == 0:
                            continue
                        updates = {}
                        for ci in range(1, len(cols)):
                            val = row[ci]
                            if not isinstance(val, str):
                                continue
                            if val.upper().startswith("FEFEFEFE"):
                                dec, hdr = crypto.decrypt_hex(val)
                                if hdr is None or "\ufffd" in dec or not CJK_RE.search(dec):
                                    continue
                                orig_cells = dec.split(",")
                                cells = list(orig_cells)
                                cell_chg = False
                                for idx, cell in enumerate(cells):
                                    if not CJK_RE.search(cell):
                                        continue
                                    if "|" not in cell and ("~" not in cell or "\\~" in cell):
                                        tr = sanitize_db_cell(cell, translate_text(cell, glossary, allow_draft=True))
                                    else:
                                        tr = translate_structured_db_cell(cell, glossary)
                                    if tr is not None:
                                        cells[idx] = tr
                                        cell_chg = True
                                if cell_chg:
                                    joined = ",".join(cells)
                                    # HARD STRUCTURAL INVARIANT: exact same column, pipe, unescaped-tilde, and newline counts
                                    if (
                                        len(joined.split(",")) == len(orig_cells)
                                        and joined.count("|") == dec.count("|")
                                        and joined.replace("\\~", "").count("~") == dec.replace("\\~", "").count("~")
                                        and joined.count("\n") == dec.count("\n")
                                        and joined.count("\r") == dec.count("\r")
                                    ):
                                        updates[cols[ci]] = crypto.encrypt_hex(joined, hdr)
                            elif CJK_RE.search(val) and "|" not in val and ("~" not in val or "\\~" in val):
                                tr = sanitize_db_cell(val, translate_text(val, glossary, allow_draft=True))
                                if tr is not None:
                                    updates[cols[ci]] = tr
                        if updates:
                            set_sql = ", ".join(f'"{k}"=?' for k in updates)
                            conn.execute(f'UPDATE "{tbl}" SET {set_sql} WHERE "{pk_col}"=?', [*updates.values(), pk])
                            db_changed = True
                if db_changed:
                    conn.commit()
                    # Post-commit integrity check
                    chk = conn.execute("PRAGMA quick_check").fetchone()
                    if not chk or chk[0] != "ok":
                        db_failed = True
                    else:
                        patched += 1
            except Exception as e:
                print(f"   [WARN] Reverting {rel} due to DB patch error: {e}")
                db_failed = True
            finally:
                conn.close()
            if db_failed:
                fp.write_bytes(orig_backup)

        elif low.endswith(".pb"):
            raw = fp.read_bytes()
            plain, hdr = crypto.decrypt_bytes(raw)
            new_pb = patch_pb_bytes(plain, glossary)
            if new_pb is not None:
                fp.write_bytes(crypto.encrypt_bytes(new_pb, hdr) if hdr is not None else new_pb)
                patched += 1

        elif low.endswith("properties.lua"):
            plain, hdr = crypto.decrypt_bytes(fp.read_bytes())
            if hdr is not None:
                txt = plain.decode("utf-8", errors="replace")
                def _sub_prop(m):
                    orig = m.group(3)
                    if not CJK_RE.search(orig):
                        return m.group(0)
                    tr = translate_text(orig, glossary, allow_draft=True)
                    if is_safe_lua_literal(orig, tr):
                        return f"{m.group(1)}{tr}{m.group(4)}"
                    return m.group(0)
                new_txt = PROP_LINE_RE.sub(_sub_prop, txt)
                if new_txt != txt:
                    fp.write_bytes(crypto.encrypt_bytes(new_txt.encode("utf-8"), hdr))
                    patched += 1

        elif low.endswith("basenumberimage.lua"):
            plain, hdr = crypto.decrypt_bytes(fp.read_bytes())
            if hdr is not None:
                txt = plain.decode("utf-8", errors="replace")
                new_txt = txt.replace('"万"', '"Vạn"').replace('"亿"', '"Ức"')
                if new_txt != txt:
                    fp.write_bytes(crypto.encrypt_bytes(new_txt.encode("utf-8"), hdr))
                    patched += 1

        elif low.endswith("config.lua") and "system/config.lua" not in low:
            plain, hdr = crypto.decrypt_bytes(fp.read_bytes())
            if hdr is not None:
                txt = plain.decode("utf-8", errors="replace")
                new_txt = re.sub(r"setAnimationInterval\s*\([^)]+\)", "setAnimationInterval(1.0 / 120.0)", txt)
                if new_txt != txt:
                    fp.write_bytes(crypto.encrypt_bytes(new_txt.encode("utf-8"), hdr))
                    patched += 1

        elif low.endswith(".lua"):
            if any(sk in rel for sk in SKIP_LUA_SUBSTR):
                continue
            plain, hdr = crypto.decrypt_bytes(fp.read_bytes())
            if hdr is not None:
                txt = plain.decode("utf-8", errors="replace")
                if CJK_RE.search(txt):
                    def _sub_lua(m):
                        orig = m.group(1)
                        if not CJK_RE.search(orig) or is_asset_path(orig):
                            return m.group(0)
                        tr = translate_text(orig, glossary, allow_draft=False)
                        if is_safe_lua_literal(orig, tr):
                            return f'"{tr}"'
                        return m.group(0)
                    def _sub_lua_sq(m):
                        orig = m.group(1)
                        if not CJK_RE.search(orig) or is_asset_path(orig):
                            return m.group(0)
                        tr = translate_text(orig, glossary, allow_draft=False)
                        if tr and tr != orig and "'" not in tr and "\\" not in tr and "\n" not in tr and "\r" not in tr and orig.count("%") == tr.count("%"):
                            return f"'{tr}'"
                        return m.group(0)
                    out_lines = []
                    for line in txt.splitlines(keepends=True):
                        if line.lstrip().startswith("--") or any(c in line for c in SKIP_LUA_LINE_CALLS):
                            out_lines.append(line)
                            continue
                        nl = LUA_LIT_RE.sub(_sub_lua, line)
                        nl = LUA_SQ_RE.sub(_sub_lua_sq, nl)
                        out_lines.append(nl)
                    new_txt = "".join(out_lines)
                    if new_txt != txt:
                        fp.write_bytes(crypto.encrypt_bytes(new_txt.encode("utf-8"), hdr))
                        patched += 1

    return patched


def query_x7_version(script_version: str) -> dict:
    params = {
        "gn": "xsg",
        "os": "android",
        "packageVersion": X7_PKG_VERSION,
        "pl": "x7sy",
        "scriptVersion": script_version,
        "time": str(int(time.time())),
    }
    raw = "".join(f"{k}={params[k]}" for k in sorted(params)) + X7_SIGN_SECRET
    sign = hashlib.md5(raw.encode("utf-8")).hexdigest()
    qs = "&".join(f"{k}={params[k]}" for k in params) + f"&sign={sign}"
    req = urllib.request.Request(f"{X7_GETVERSION_URL}?{qs}", headers={"User-Agent": "OMG3Q-Sync/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def download_file(url: str, dst: Path, fallback_url: str | None = None):
    urls = [url] + ([fallback_url] if fallback_url and fallback_url != url else [])
    last_err = None
    for attempt in range(3):
        for u in urls:
            try:
                req = urllib.request.Request(u, headers={"User-Agent": "OMG3Q-Sync/1.0"})
                with urllib.request.urlopen(req, timeout=60) as r, open(dst, "wb") as f:
                    shutil.copyfileobj(r, f)
                return
            except Exception as e:
                last_err = e
                print(f"   [Retry {attempt+1}] {u} failed: {e}")
                time.sleep(2)
    raise last_err


def compute_baseline_id(parts: list[dict]) -> str:
    lines = [f"{p['filename']}:{p['size']}:{p['sha256'].lower()}" for p in parts]
    return "base_" + hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]


def index_zip_resources(zip_path: Path) -> dict[str, tuple[int, str]]:
    protected = {"scripts/system/Application.lua", "scripts/system/Updater.lua", "scripts/main.lua"}
    out: dict[str, tuple[int, str]] = {}
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir() or info.filename.endswith("/") or not info.filename.startswith("Resources/"):
                continue
            rel = info.filename[len("Resources/"):]
            if not rel or rel in protected:
                continue
            h = hashlib.sha256()
            sz = 0
            with zf.open(info, "r") as ef:
                while True:
                    b = ef.read(65536)
                    if not b:
                        break
                    h.update(b)
                    sz += len(b)
            out[rel] = (sz, h.hexdigest())
    return out


def build_verified_delta_patch(base_zip: Path, target_zip: Path, out_patch: Path) -> dict:
    base_idx = index_zip_resources(base_zip)
    target_idx = index_zip_resources(target_zip)
    changed = sorted(k for k in target_idx if k not in base_idx or target_idx[k] != base_idx[k])
    deleted = sorted(k for k in base_idx if k not in target_idx)
    del_bytes = ("\n".join(deleted) + ("\n" if deleted else "")).encode("utf-8")
    del_sha = hashlib.sha256(del_bytes).hexdigest()
    dirs: set[str] = set()
    for rel in changed:
        arc = "Resources/" + rel
        segs = arc.split("/")
        for i in range(1, len(segs)):
            dirs.add("/".join(segs[:i]) + "/")
    with zipfile.ZipFile(target_zip, "r") as zt, zipfile.ZipFile(out_patch, "w", compression=zipfile.ZIP_DEFLATED) as zp:
        for d in sorted(dirs):
            zi = zipfile.ZipInfo(d)
            zi.external_attr = 0o40755 << 16
            zp.writestr(zi, b"")
        if deleted:
            zp.writestr("delete_list.txt", del_bytes)
        for rel in changed:
            arc = "Resources/" + rel
            zp.writestr(arc, zt.read(arc))
    # Strict byte-for-byte tree equivalence verification
    sim = dict(base_idx)
    for d in deleted:
        sim.pop(d, None)
    sim.update(index_zip_resources(out_patch))
    if sim != target_idx:
        raise RuntimeError(f"Delta patch tree equivalence FAILED! diff={len(set(sim) ^ set(target_idx))}")
    sz, cnt, sha = verify_zip_structure(out_patch)
    return {"size": sz, "sha256": sha, "file_count": cnt, "delete_count": len(deleted), "delete_list_sha256": del_sha}


def cleanup_hf_repo(api, manifest: dict, manifest_v2: dict | None = None):
    """Remove obsolete APKs / stray res_part or patch zips not in manifests, then squash Git LFS history."""
    keep = {".gitattributes", "README.md", "manifest.json", "manifest_v2.json", "OMG3Q_X7_VietHoa_v7_Lite.apk"}
    if manifest.get("apk"):
        keep.add(manifest["apk"])
    if manifest.get("apk_lite"):
        keep.add(manifest["apk_lite"])
    for p in manifest.get("parts", []):
        if p.get("filename"):
            keep.add(p["filename"])
    if manifest_v2:
        for p in manifest_v2.get("patches", []):
            if p.get("filename"):
                keep.add(p["filename"])

    files = api.list_repo_files(repo_id=HF_REPO, repo_type="dataset")
    deleted = 0
    for f in files:
        if f in keep:
            continue
        if f.endswith(".apk") or f.startswith("res_part_") or f.startswith("patch_"):
            print(f"   Deleting obsolete file from HF: {f}")
            api.delete_file(path_in_repo=f, repo_id=HF_REPO, repo_type="dataset", commit_message=f"Remove obsolete {f}")
            deleted += 1

    print(f"   Squashing commit history on {HF_REPO} to reclaim LFS storage (deleted {deleted} obsolete file(s))...")
    api.super_squash_history(
        repo_id=HF_REPO,
        repo_type="dataset",
        commit_message="Auto-squash history to reclaim LFS storage",
    )
    print("   History squashed successfully!")


def sha256_file_streaming(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_zip_structure(zip_path: Path) -> tuple[int, int, str]:
    """Verify ZIP has explicit directory entries, no zip-slip, non-zero files, and return (size, file_count, sha256)."""
    if not zip_path.exists():
        raise RuntimeError(f"ZIP not found: {zip_path}")
    dir_entries: set[str] = set()
    file_count = 0
    needed_dirs: set[str] = set()
    with zipfile.ZipFile(zip_path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise RuntimeError(f"Corrupt ZIP entry detected: {bad}")
        for info in zf.infolist():
            name = info.filename
            if not name or name.startswith("/") or name.startswith("\\") or ".." in name.split("/"):
                raise RuntimeError(f"Unsafe ZIP path detected: {name}")
            if name.endswith("/"):
                dir_entries.add(name)
            else:
                file_count += 1
                parts = name.split("/")
                for i in range(1, len(parts)):
                    needed_dirs.add("/".join(parts[:i]) + "/")
    if file_count == 0:
        raise RuntimeError(f"ZIP contains zero files: {zip_path}")
    missing_dirs = sorted(needed_dirs - dir_entries)
    if missing_dirs:
        raise RuntimeError(f"ZIP missing {len(missing_dirs)} explicit directory entries (e.g. {missing_dirs[:3]})")
    size = zip_path.stat().st_size
    sha256 = sha256_file_streaming(zip_path)
    return size, file_count, sha256


def verify_remote_hf_file(part_name: str, expected_size: int, expected_sha256: str, max_attempts: int = 3) -> None:
    """Download uploaded file back from Hugging Face via streaming and verify exact size + SHA-256."""
    url = f"https://huggingface.co/datasets/{HF_REPO}/resolve/main/{part_name}"
    last_err = None
    for attempt in range(1, max_attempts + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "OMG3Q-Sync-Verify/2.0", "Cache-Control": "no-cache"})
            h = hashlib.sha256()
            got_bytes = 0
            with urllib.request.urlopen(req, timeout=180) as r:
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    h.update(chunk)
                    got_bytes += len(chunk)
            got_sha = h.hexdigest()
            if got_bytes != expected_size:
                raise RuntimeError(f"Remote size mismatch: got {got_bytes} != expected {expected_size}")
            if got_sha.lower() != expected_sha256.lower():
                raise RuntimeError(f"Remote SHA-256 mismatch: got {got_sha} != expected {expected_sha256}")
            print(f"   Remote HF verification PASSED ({got_bytes} bytes, SHA256={got_sha})")
            return
        except Exception as e:
            last_err = e
            print(f"   [Verify retry {attempt}/{max_attempts}] failed: {e}")
            if attempt < max_attempts:
                time.sleep(5 * attempt)
    raise RuntimeError(f"Remote HF verification FAILED for {part_name}; keeping old manifest.json intact: {last_err}")


def write_sync_log(cur_ver: str, new_ver: str, part_name: str, size: int, sha256: str, status: str) -> None:
    summary = (
        f"### OMG3Q X7 VietSub Sync Log (Internal Test)\n"
        f"- **Version:** `{cur_ver}` -> `{new_ver}`\n"
        f"- **Package:** `{part_name}` ({size} bytes / {size / 1048576:.2f} MiB)\n"
        f"- **SHA-256:** `{sha256}`\n"
        f"- **Result:** `{status}`\n"
    )
    print(summary)
    gh_sum = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if gh_sum:
        with open(gh_sum, "a", encoding="utf-8") as sf:
            sf.write(summary + "\n")


def run_self_test():
    # Verify escaped \~ (BabelTime comma escape) is allowed while raw delimiters & % mismatches are blocked
    assert sanitize_db_cell("少年，英雄", "Thiếu niên\\~ anh hùng") == "Thiếu niên\\~ anh hùng", "Escaped \\~ must be allowed"
    assert sanitize_db_cell("A，B", "A, B") == "A; B", "Raw comma must be converted to semicolon"
    assert sanitize_db_cell("A", "A|B") is None, "Raw pipe must be rejected"
    assert sanitize_db_cell("A", "A~B") is None, "Unescaped tilde must be rejected"
    assert sanitize_db_cell("Gây %s sát thương", "Gây sát thương") is None, "Format % mismatch must be rejected"
    # Verify post-join row invariant allows escaped \~ without counting it as array separator ~
    orig = "男主角,少年，英雄,217|50~174|50"
    joined = "Nam Chủ Tướng,Thiếu niên\\~ anh hùng,217|50~174|50"
    assert len(joined.split(",")) == len(orig.split(","))
    assert joined.count("|") == orig.count("|")
    assert joined.replace("\\~", "").count("~") == orig.replace("\\~", "").count("~")
    assert is_safe_lua_literal("攻击+%d%%", "Công+%d%%")
    assert not is_safe_lua_literal("攻击+%d%%", 'Công "+%d%%')
    assert not is_safe_lua_literal("攻击+%d", "Công+")
    # Verify ZIP structure gate (good ZIP passes, missing dir entry fails, zip-slip fails)
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        good_z = td_p / "good.zip"
        with zipfile.ZipFile(good_z, "w") as zf:
            zf.writestr("Resources/", b"")
            zf.writestr("Resources/a.txt", b"ok")
        sz, cnt, sha = verify_zip_structure(good_z)
        assert sz > 0 and cnt == 1 and len(sha) == 64
        nodir_z = td_p / "nodir.zip"
        with zipfile.ZipFile(nodir_z, "w") as zf:
            zf.writestr("Resources/a.txt", b"ok")
        try:
            verify_zip_structure(nodir_z)
            raise AssertionError("nodir_z should have failed")
        except RuntimeError:
            pass
        slip_z = td_p / "slip.zip"
        with zipfile.ZipFile(slip_z, "w") as zf:
            zf.writestr("../evil.txt", b"x")
        try:
            verify_zip_structure(slip_z)
            raise AssertionError("slip_z should have failed")
        except RuntimeError:
            pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Check version only, do not upload")
    parser.add_argument("--cleanup-now", action="store_true", help="Force cleanup obsolete files and squash HF history")
    parser.add_argument("--self-test", action="store_true", help="Run invariant self-tests and exit")
    args = parser.parse_args()

    run_self_test()
    if args.self_test:
        print("SELF-TEST OK!")
        return

    print(f"1. Fetching manifest from {HF_MANIFEST_URL}...")
    with urllib.request.urlopen(HF_MANIFEST_URL, timeout=20) as r:
        manifest = json.loads(r.read().decode("utf-8"))

    cur_ver = manifest.get("x7_tar_version") or DEFAULT_LAST_VERSION
    print(f"   Current HF x7_tar_version = {cur_ver}, total_parts = {manifest.get('total_parts')}")

    print(f"2. Querying X7game getversion for scriptVersion={cur_ver}...")
    ver_info = query_x7_version(cur_ver)
    if ver_info.get("errornu") != "0":
        raise RuntimeError(f"X7 getversion error: {ver_info}")

    scripts = ver_info.get("script") or []
    if not scripts:
        print("   No new hot-update from X7game. Hugging Face is already up-to-date!")
        if args.cleanup_now and not args.dry_run:
            hf_token = os.environ.get("HF_TOKEN", "").strip()
            if not hf_token:
                raise RuntimeError("HF_TOKEN environment variable is required for cleanup")
            from huggingface_hub import HfApi

            mf_v2 = None
            try:
                v2_url = f"https://huggingface.co/datasets/{HF_REPO}/raw/main/manifest_v2.json"
                with urllib.request.urlopen(v2_url, timeout=20) as r2:
                    mf_v2 = json.loads(r2.read().decode("utf-8"))
            except Exception as e2:
                print(f"   No manifest_v2.json found ({e2}); keeping legacy files only.")
            cleanup_hf_repo(HfApi(token=hf_token), manifest, mf_v2)
        return

    latest_pkg = scripts[-1]
    new_ver = latest_pkg["tar_version"]
    print(f"   NEW HOT-UPDATE FOUND: {cur_ver} -> {new_ver} ({len(scripts)} package(s))")
    if args.dry_run:
        return

    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if not hf_token:
        raise RuntimeError("HF_TOKEN environment variable is required to upload to Hugging Face")

    crypto = MasterCrypto(MASTER_BIN)
    glossary = load_dict()
    print(f"   Loaded {len(glossary):,} dictionary entries.")

    static_url = ver_info.get("static_url") or "http://static.zuiyouxi.com/sg2/resOL"
    spare_url = ver_info.get("spare_static_url") or "http://static1.zuiyouxi.com/sg2/resOL"
    part_name = "res_part_16.zip"

    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        merged_res = tmp_p / "Resources"
        merged_res.mkdir(parents=True, exist_ok=True)

        # Merge into existing res_part_16.zip so we never accumulate res_part_17, 18, 19...
        prev_base_id = compute_baseline_id(manifest["parts"])
        existing_p16 = tmp_p / "existing_part16.zip"
        has_prev_p16 = False
        existing_p16_url = f"https://huggingface.co/datasets/{HF_REPO}/resolve/main/{part_name}"
        try:
            print(f"   Downloading existing {part_name} (baseline {prev_base_id}) to merge in-place...")
            download_file(existing_p16_url, existing_p16)
            with zipfile.ZipFile(existing_p16, "r") as zf:
                zf.extractall(tmp_p)
            has_prev_p16 = True
        except Exception as e:
            print(f"   No existing {part_name} to merge ({e}), creating fresh.")

        for idx, pkg in enumerate(scripts):
            zip_path = tmp_p / f"pkg_{idx}.zip"
            with open(zip_path, "wb") as out_f:
                for fn in pkg["files"]:
                    part_tmp = tmp_p / fn
                    dl_url = f"{static_url}{pkg['path']}/{fn}"
                    fb_url = f"{spare_url}{pkg['path']}/{fn}"
                    print(f"   Downloading {dl_url}...")
                    download_file(dl_url, part_tmp, fallback_url=fb_url)
                    out_f.write(part_tmp.read_bytes())
                    part_tmp.unlink()
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(tmp_p)
            zip_path.unlink()

        patched_cnt = patch_extracted_resources(merged_res, crypto, glossary)
        print(f"   Translated {patched_cnt} hot-update files.")

        out_zip = tmp_p / part_name
        dirs: set[str] = set()
        files_to_zip = []
        for fp in sorted(merged_res.rglob("*")):
            if fp.is_file():
                arc = fp.relative_to(tmp_p).as_posix()
                parts = arc.split("/")
                for i in range(1, len(parts)):
                    dirs.add("/".join(parts[:i]) + "/")
                files_to_zip.append((fp, arc))
        with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for d in sorted(dirs):
                zi = zipfile.ZipInfo(d)
                zi.external_attr = 0o40755 << 16
                zout.writestr(zi, b"")
            for fp, arc in files_to_zip:
                zout.write(fp, arc)

        size, file_count, sha256 = verify_zip_structure(out_zip)
        print(f"   Local ZIP verified: {part_name} ({size} bytes / {size / 1048576:.2f} MiB, {file_count} files, SHA256={sha256})")
        # Keep base res_part_01..15 + single merged res_part_16.zip
        manifest["parts"] = [p for p in manifest["parts"] if p["filename"] != part_name]
        manifest["parts"].append({"filename": part_name, "size": size, "sha256": sha256})
        manifest["total_parts"] = len(manifest["parts"])
        manifest["x7_tar_version"] = new_ver
        manifest["x7_svn"] = latest_pkg.get("mSvnVer", manifest.get("x7_svn", 0))
        manifest["x7_csv_svn"] = latest_pkg.get("mCsvSvnVer", manifest.get("x7_csv_svn", 0))
        new_target_id = compute_baseline_id(manifest["parts"])

        # Build verified delta patch from prev_base_id -> new_target_id
        patch_meta = None
        patch_zip = None
        if has_prev_p16 and prev_base_id != new_target_id:
            patch_name = f"patch_{prev_base_id}_to_{new_target_id}.zip"
            patch_zip = tmp_p / patch_name
            p_stats = build_verified_delta_patch(existing_p16, out_zip, patch_zip)
            patch_meta = {
                "base_id": prev_base_id,
                "target_id": new_target_id,
                "filename": patch_name,
                "size": p_stats["size"],
                "sha256": p_stats["sha256"],
                "delete_count": p_stats["delete_count"],
                "delete_list_sha256": p_stats["delete_list_sha256"],
            }
            print(f"   Delta patch verified: {patch_name} ({p_stats['size']} bytes / {p_stats['size']/1048576:.2f} MiB, deletes={p_stats['delete_count']})")

        manifest_v2 = {
            "schema_version": 2,
            "apk": manifest.get("apk", "OMG3Q_X7_VietHoa_v7.apk"),
            "apk_lite": manifest.get("apk_lite", "OMG3Q_X7_VietHoa_v7_Lite.apk"),
            "apk_size": manifest.get("apk_size", 0),
            "x7_tar_version": new_ver,
            "x7_svn": manifest["x7_svn"],
            "x7_csv_svn": manifest["x7_csv_svn"],
            "target_id": new_target_id,
            "total_parts": len(manifest["parts"]),
            "full_parts": manifest["parts"],
            "full_fallback": manifest["parts"][-1],
            "patches": [patch_meta] if patch_meta else [],
        }

        mf_out = tmp_p / "manifest.json"
        mf_out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        mf_v2_out = tmp_p / "manifest_v2.json"
        mf_v2_out.write_text(json.dumps(manifest_v2, ensure_ascii=False, indent=2), encoding="utf-8")

        from huggingface_hub import HfApi

        api = HfApi(token=hf_token)
        try:
            print(f"3. Uploading merged {part_name} ({size / 1048576:.2f} MiB) to {HF_REPO}...")
            api.upload_file(path_or_fileobj=str(out_zip), path_in_repo=part_name, repo_id=HF_REPO, repo_type="dataset")
            if patch_zip and patch_meta:
                print(f"3b. Uploading delta {patch_meta['filename']} ({patch_meta['size'] / 1048576:.2f} MiB) to {HF_REPO}...")
                api.upload_file(path_or_fileobj=str(patch_zip), path_in_repo=patch_meta["filename"], repo_id=HF_REPO, repo_type="dataset")
            print(f"4. Verifying uploaded artifacts on Hugging Face before updating manifests...")
            verify_remote_hf_file(part_name, size, sha256)
            if patch_meta:
                verify_remote_hf_file(patch_meta["filename"], patch_meta["size"], patch_meta["sha256"])
            print("5. Uploading updated manifest.json (v1 legacy) and manifest_v2.json (v2 delta)...")
            api.upload_file(path_or_fileobj=str(mf_out), path_in_repo="manifest.json", repo_id=HF_REPO, repo_type="dataset")
            api.upload_file(path_or_fileobj=str(mf_v2_out), path_in_repo="manifest_v2.json", repo_id=HF_REPO, repo_type="dataset")
            print("6. Cleaning obsolete files and squashing HF history (force_cleanup=true)...")
            cleanup_hf_repo(api, manifest, manifest_v2)
            write_sync_log(cur_ver, new_ver, part_name, size, sha256, "SUCCESS")
            print(f"DONE! Synced {cur_ver} -> {new_ver} (target_id={new_target_id}).")
        except Exception as sync_err:
            write_sync_log(cur_ver, new_ver, part_name, size, sha256, f"FAILED (old manifests preserved): {sync_err}")
            raise


if __name__ == "__main__":
    main()
