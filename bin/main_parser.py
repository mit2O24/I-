#!/usr/bin/env python3
# parser.py — безопасная версия с debug-режимом

import re
from typing import List, Tuple

class Parser:
    def __init__(self, tokens: List[Tuple[str, str]], debug: bool = False):
        self.tokens = tokens
        self.pos = 0
        self.debug = debug  # включение/выключение отладочного вывода

    # === Вспомогательные методы ===
    def log_enter(self, name):
        if self.debug:
            tok = self.peek()
            print(f"[DBG→] Enter {name} | next={tok}", flush=True)

    def log_exit(self, name, result=None):
        if self.debug:
            print(f"[DBG←] Exit {name} | result={result}", flush=True)


    def log(self, *args):
        """Печатает отладочные сообщения, если debug=True"""
        if self.debug:
            print("[DBG]", *args, flush=True)

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else ("EOF", "")

    def peek_ahead(self, n):
        idx = self.pos + n
        return self.tokens[idx] if idx < len(self.tokens) else ("EOF", "")

    def consume(self, expected=None):
        tok = self.peek()
        if expected and tok[0] != expected:
            raise SyntaxError(f"Expected {expected}, got {tok}")
        self.log(f"consume {tok}")
        self.pos += 1
        return tok

    def _parse_call_expr(self, toks, has_method=False):
        if has_method:
            callee = toks[0][1]
            method = toks[2][1]
            args_tokens = toks[4:-1]  # после LPAREN до RPAREN
        else:
            callee = toks[0][1]
            method = None
            args_tokens = toks[2:-1]

        # Разбиваем аргументы на отдельные токенные списки
        args = []
        current = []
        for t in args_tokens:
            if t[0] == "COMMA":
                if current:
                    args.append(self._parse_subexpr(current))
                    current = []
            else:
                current.append(t)

        if current:
            args.append(self._parse_subexpr(current))

        return {
            "type": "Call",
            "callee": {"type": "Identifier", "value": callee},
            "method": {"type": "Identifier", "value": method} if method else None,
            "args": args
        }

    def _parse_subexpr(self, toks):
        # Один токен
        if len(toks) == 1:
            return self._token_to_ast(toks[0])
        # Иначе raw
        txt = "".join(x[1] for x in toks).strip()
        return {"type": "Raw", "value": txt}

    def _parse_call_light(self, toks):
        # Ищем первую LPAREN
        idx = None
        for i, t in enumerate(toks):
            if t[0] == "LPAREN":
                idx = i
                break

        if idx is None:
            # странно, но безопасно
            return {"type": "Raw", "value": "".join(x[1] for x in toks)}

        # callee может быть:
        # a
        # a:b
        # a:b:c
        parts = []
        for t in toks[:idx]:
            if t[0] == "IDENT":
                parts.append(t[1])

        callee = parts[0] if parts else "<error>"
        method = parts[1] if len(parts) > 1 else None
        # Если нужно — можешь сделать и цепочку: parts[1:], чтобы поддерживать a:b:c

        # Аргументы — всё между LPAREN и тем моментом, где parse_expr остановилось
        arg_tokens = toks[idx + 1:]

        # Парсим аргументы простым делением по запятым
        args = []
        current = []
        for t in arg_tokens:
            if t[0] == "COMMA":
                if current:
                    args.append(self._parse_subexpr(current))
                    current = []
            else:
                current.append(t)

        if current:
            args.append(self._parse_subexpr(current))

        return {
            "type": "Call",
            "callee": {"type": "Identifier", "value": callee},
            "method": {"type": "Identifier", "value": method} if method else None,
            "args": args
        }

    # === Основной парсинг ===
    def parse(self):
        body = []
        while self.peek()[0] != "EOF":
            node = self.parse_top_level()
            if node:
                body.append(node)
        return {"type": "Program", "body": body}

    def parse_top_level(self):
        tok = self.peek()
        self.log(f"top-level: {tok}")

        if tok[0] == "CREATE":
            return self.parse_create()

        if tok[0] == "RAW_DIRECTIVE":
            text = self.consume("RAW_DIRECTIVE")[1].strip()
            if text.startswith("#load"):
                rest = text[len("#load"):].strip().rstrip(";").strip()
                return {"type": "Include", "name": rest}
            return {"type": "Directive", "text": text}

        self.consume()
        return None

    def parse_create(self):
        self.consume("CREATE")
        tag = self.consume("TAG")[1][1:-1]
        name = self.consume("IDENT")[1]

        pattern = None
        if self.peek()[0] == "REGEXLIT":
            raw = self.consume("REGEXLIT")[1]
            pattern = raw[1:-1]

        params = []
        if self.peek()[0] == "LPAREN":
            self.consume("LPAREN")
            while self.peek()[0] != "RPAREN":
                t = self.consume()
                if t[0] != "COMMA":
                    params.append(t[1])
            self.consume("RPAREN")

        mods = []
        if self.peek()[0] == "LBRACK":
            self.consume("LBRACK")
            while self.peek()[0] != "RBRACK":
                t = self.consume()
                if t[0] == "IDENT":
                    mods.append(t[1])
            self.consume("RBRACK")

        body = []
        if self.peek()[0] == "LBRACE":
            self.consume("LBRACE")
            while self.peek()[0] not in ("RBRACE", "EOF"):
                stmt = self.parse_statement()
                if stmt:
                    body.append(stmt)
            if self.peek()[0] == "RBRACE":
                self.consume("RBRACE")

        return {
            "type": "Create",
            "tag": tag,
            "name": name,
            "pattern": pattern,
            "params": params,
            "mods": mods,
            "body": body
        }

    # === Парсинг выражений и операторов ===
    def parse_statement(self):
        tok = self.peek()
        self.log(f"parse_statement: {tok}")

        # Защита от рекурсии на закрывающих скобках
        if tok[0] in ("RBRACE", "EOF", "SEMICOLON"):
            self.log("found end of block or EOF")
            exit()

        # var decl
        if tok[0] == "IDENT" and tok[1] in ("int", "string", "float", "list", "bool", "any"):
            vtype = self.consume()[1]
            name = self.consume("IDENT")[1]
            value = None

            if self.peek()[0] == "ASSIGN":
                self.consume("ASSIGN")
                value = self.parse_expr()

            if self.peek()[0] == "SEMICOLON":
                self.consume("SEMICOLON")

            result = {"type": "VarDecl", "varType": vtype, "name": name, "value": value}
            self.log_exit("parse_statement", result)
            return result

        # --- write / input ---
        if tok[0] == "IDENT" and self.peek_ahead(1)[0] == "COLON":
            key = self.consume("IDENT")[1]
            self.consume("COLON")
            target = self.consume("IDENT")[1]
            self.consume("LPAREN")

            exprs = []
            self.log(f"begin parse args for {key}:{target}")
            while self.peek()[0] not in ("RPAREN", "EOF"):
                self.log("arg token", self.peek())
                exprs.append(self.parse_expr())
                if self.peek()[0] == "COMMA":
                    self.consume("COMMA")

            # Закрывающая скобка
            if self.peek()[0] == "RPAREN":
                self.consume("RPAREN")

            # Точка с запятой
            if self.peek()[0] == "SEMICOLON":
                self.consume("SEMICOLON")

            node_type = "Input" if key == "input" else "write"
            return {"type": node_type, "kind": key, "target": target, "exprs": exprs}

            # --- Просто пропуск ---
        self.consume()
        return None

    def parse_expr(self):
        toks = []
        while self.peek()[0] not in ("SEMICOLON", "COMMA", "RPAREN", "EOF"):
            toks.append(self.consume())

        # Пустое выражение
        if not toks:
            return {"type": "Literal", "value": None}

        # --- Проверка на функцию ---
        if toks[0][0] == "IDENT" and any(t[0] == "LPAREN" for t in toks):
            return self._parse_call_light(toks)

        # Одно токеновое значение
        if len(toks) == 1:
            return self._token_to_ast(toks[0])

        # Иначе — нераспознанное выражение
        txt = "".join(x[1] for x in toks).strip()
        return {"type": "Raw", "value": txt}




    def _token_to_ast(self, tok):
        typ, val = tok



        # === Обычная логика ===
        if typ == "STRING":
            return {"type": "Literal", "value": val}

        if typ == "NUMBER":
            return {"type": "Literal",
                    "value": float(val) if '.' in val else int(val)}

        if typ == "IDENT":
            return {"type": "Identifier", "value": val}

        return {"type": "Raw", "value": val}