#!/usr/bin/env python3
import os
import json
import main_lexer as lx
import main_parser as ps

SRC_DIR = "lib/bin"
OUT_DIR = "lib/bin"

def compile_file(src_path, out_path):
    print(f"[compiler] compiling {src_path} -> {out_path}")
    with open(src_path, "r", encoding="utf-8") as f:
        code = f.read()

    tokens = lx.lex(code)
    ast = ps.Parser(tokens).parse()

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(ast, f, ensure_ascii=False, indent=2)

def compile_all():
    for root, _, files in os.walk(SRC_DIR):
        for file in files:
            if file.endswith(".infc"):
                src = os.path.join(root, file)
                rel = os.path.relpath(src, SRC_DIR)
                out = os.path.join(OUT_DIR, os.path.splitext(rel)[0] + ".ic")
                os.makedirs(os.path.dirname(out), exist_ok=True)
                compile_file(src, out)

if __name__ == "__main__":
    compile_all()
