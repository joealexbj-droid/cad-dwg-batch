#!/usr/bin/env python3
"""Batch DWG intake + extraction for the cad-dwg-batch skill.

For each DWG file:
  1. Intake check: version code (first 6 bytes), size, md5.
  2. Convert to DXF with LibreDWG dwg2dxf (local binary, no network).
  3. Parse the DXF (stdlib only) and write one JSON per drawing with:
     encoding, layers, block_defs, insert_refs, texts, attribs,
     file, dxf_size, status
     - texts:   every TEXT/MTEXT string, in file order
     - attribs: ATTRIB tag/value pairs that follow INSERTs (title blocks)

Usage:
  python3 dwg_extract.py --out <outdir> file1.dwg [file2.dwg ...]
  python3 dwg_extract.py --out <outdir> --dir <dir-with-dwgs>

LibreDWG binary dir can be overridden with DWG_BIN env var.
Default: ~/workspace/tools/dwg/install/bin
"""
import argparse, hashlib, json, os, subprocess, sys, tempfile

DWG_BIN = os.environ.get(
    "DWG_BIN", os.path.expanduser("~/workspace/tools/dwg/install/bin"))

VERSIONS = {
    "AC1006": "R10", "AC1009": "R11/R12", "AC1012": "R13", "AC1014": "R14",
    "AC1015": "AutoCAD 2000", "AC1018": "AutoCAD 2004",
    "AC1021": "AutoCAD 2007", "AC1024": "AutoCAD 2010",
    "AC1027": "AutoCAD 2013", "AC1032": "AutoCAD 2018",
}


CODEPAGES = {"ANSI_936": "gbk", "ANSI_950": "big5", "ANSI_1252": "cp1252",
             "ANSI_932": "shift_jis", "ANSI_949": "cp949"}


def decode_dxf(raw):
    """DXF written by dwg2dxf follows the drawing codepage ($DWGCODEPAGE).

    Chinese drawings are usually ANSI_936 (GBK); decoding them as UTF-8
    destroys every Chinese character, so honour the codepage first.
    """
    head = raw[:4096].decode("ascii", errors="ignore")
    enc = "utf-8"
    for cp, codec in CODEPAGES.items():
        if cp in head:
            enc = codec
            break
    text = raw.decode(enc, errors="replace")
    if enc == "utf-8" and text.count("�") > 200:
        alt = raw.decode("gbk", errors="replace")
        if alt.count("�") < text.count("�"):
            return alt, "gbk (fallback)"
    return text, enc


def parse_dxf(path):
    """Return (pairs, encoding) from a DXF file, tolerant of bad bytes."""
    with open(path, "rb") as f:
        raw = f.read()
    text, enc = decode_dxf(raw)
    lines = text.splitlines()
    pairs = []
    for i in range(0, len(lines) - 1, 2):
        code = lines[i].strip()
        if code.isdigit() or (code.startswith("-") and code[1:].isdigit()):
            pairs.append((int(code), lines[i + 1]))
    return pairs, enc


def extract_entities(pairs):
    layers, block_defs, insert_refs, texts, attribs = [], [], [], [], []
    seen_layers = set()
    current = None          # current entity type
    buf = {}                # code -> [values] for current entity
    pending_insert = False  # an INSERT with ATTRIBs following

    def flush():
        nonlocal current, buf, pending_insert
        if current == "LAYER":
            name = (buf.get(2) or [""])[0]
            if name and name not in seen_layers:
                seen_layers.add(name)
                layers.append(name)
        elif current == "BLOCK":
            name = (buf.get(2) or [""])[0]
            if name:
                block_defs.append(name)
        elif current == "INSERT":
            name = (buf.get(2) or [""])[0]
            if name:
                insert_refs.append(name)
            pending_insert = True
            return  # keep pending_insert state
        elif current in ("TEXT", "MTEXT"):
            parts = buf.get(3, []) + buf.get(1, [])
            s = "".join(parts).strip()
            if s:
                texts.append(s)
            pending_insert = False
        elif current == "ATTRIB":
            tag = (buf.get(2) or [""])[0]
            val = (buf.get(1) or [""])[0]
            if tag:
                attribs.append({"tag": tag, "value": val})
        elif current == "SEQEND":
            pending_insert = False
        else:
            if current not in ("ATTRIB",):
                pending_insert = False if current else pending_insert
        current, buf = None, {}

    for code, value in pairs:
        if code == 0:
            flush()
            current = value.strip()
            buf = {}
        else:
            buf.setdefault(code, []).append(value)
    flush()
    return layers, block_defs, insert_refs, texts, attribs


def process(path, outdir):
    rec = {"file": os.path.basename(path), "status": "failed"}
    with open(path, "rb") as f:
        head = f.read(6).decode("ascii", errors="replace")
        data = f.read()
    rec["version_code"] = head
    rec["version"] = VERSIONS.get(head, "unknown")
    rec["size"] = os.path.getsize(path)
    rec["md5"] = hashlib.md5(head.encode() + data).hexdigest()
    dwg2dxf = os.path.join(DWG_BIN, "dwg2dxf")
    with tempfile.TemporaryDirectory() as td:
        dxf = os.path.join(td, "out.dxf")
        r = subprocess.run([dwg2dxf, "-o", dxf, path],
                           capture_output=True, text=True, timeout=600)
        if not os.path.exists(dxf):
            rec["error"] = (r.stderr or "dwg2dxf produced no DXF")[-500:]
            return rec
        rec["dxf_size"] = os.path.getsize(dxf)
        pairs, enc = parse_dxf(dxf)
    layers, block_defs, insert_refs, texts, attribs = extract_entities(pairs)
    rec.update({
        "encoding": enc,
        "layers": layers, "block_defs": block_defs,
        "insert_refs": insert_refs, "texts": texts, "attribs": attribs,
        "status": "ok",
    })
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--dir")
    ap.add_argument("files", nargs="*")
    a = ap.parse_args()
    files = list(a.files)
    if a.dir:
        files += sorted(os.path.join(a.dir, f) for f in os.listdir(a.dir)
                        if f.lower().endswith(".dwg"))
    if not files:
        print("no DWG files given", file=sys.stderr)
        return 2
    os.makedirs(a.out, exist_ok=True)
    summary = []
    for i, path in enumerate(files):
        rec = process(path, a.out)
        with open(os.path.join(a.out, f"{i:02d}.json"), "w",
                  encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=1)
        summary.append({k: rec.get(k) for k in
                        ("file", "version", "size", "md5", "status")})
        print(f"[{i:02d}] {rec['status']}  {rec['file']}  "
              f"{rec.get('version','')}  texts={len(rec.get('texts',[]))} "
              f"attribs={len(rec.get('attribs',[]))}")
    with open(os.path.join(a.out, "intake.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    ok = sum(1 for s in summary if s["status"] == "ok")
    print(f"done: {ok}/{len(summary)} ok -> {a.out}")
    return 0 if ok == len(summary) else 1


if __name__ == "__main__":
    sys.exit(main())
