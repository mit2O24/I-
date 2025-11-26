#!/usr/bin/env python3
# lexer.py - tokenizes Infinity .infc files into (TYPE, text) tokens.
import re
from typing import List, Tuple

TOKEN_SPEC = [
    ("SKIP",        r"[ \t\r\n]+"),
    ("REGEXLIT",    r"\^([^\^\\]|\\.)*\^"),
    ("CREATE",      r"\bcreate\b"),
    ("TAG",         r"<[A-Za-z_][A-Za-z0-9_]*>"),
    ("RAW_DIRECTIVE", r"\#[^{;\r\n]+"),
    ("SCOPE",       r"::"),
    ("IDENT",       r"[A-Za-z_][A-Za-z0-9_]*"),
    ("NUMBER",      r"\d+(\.\d+)?"),
    ("STRING",      r'\"([^\"\\\\]|\\\\.)*\"'),
    ("LPAREN",      r"\("), ("RPAREN", r"\)"),
    ("LBRACK",      r"\["), ("RBRACK", r"\]"),
    ("LBRACE",      r"\{"), ("RBRACE", r"\}"),
    ("COMMA",       r","),
    ("SEMICOLON",   r";"),
    ("ASSIGN",      r"="),
    ("PLUS",        r"\+"), ("MINUS", r"-"), ("MUL", r"\*"), ("DIV", r"/"),
    ("COLON",       r":"),
    ("OTHER",       r"."),
]

MASTER = re.compile("|".join("(?P<%s>%s)" % pair for pair in TOKEN_SPEC), re.S)

def lex(code: str):
    # lexer. no comments.

    tokens = []
    pos = 0
    while pos < len(code):
        m = MASTER.match(code, pos)
        if not m:
            raise SyntaxError("Unexpected input at: " + code[pos:pos+20])
        kind = m.lastgroup
        txt = m.group(kind)
        pos = m.end()
        if kind == "SKIP":
            continue
        tokens.append((kind, txt))
    tokens.append(("EOF",""))
    return tokens
