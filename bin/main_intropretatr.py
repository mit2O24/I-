#!/usr/bin/env python3
# main_interpreter.py
"""
Полный интерпретатор AST (.ic JSON) + гибкий загрузчик библиотек.

Особенности:
 - гибкий поиск модулей (std, bin.std, bin/std, bin/std/print)
 - рекурсивная загрузка .ic из папок
 - предотвращение двойной загрузки одного пути
 - регистрация функций (включая вложенные внутри классов)
 - исполнение main-класса
 - поддержка If, Write, Input, Call, VarDecl, Assignment, Directive, Include
 - простой debug режим
"""

import os
import sys
import json
import re
from typing import List, Dict, Any, Optional

class Interpreter:
    def __init__(self, libs_dirs: Optional[List[str]] = None, debug: bool = False):
        cwd = os.getcwd()
        # По умолчанию смотрим в несколько разумных мест — подстрой при необходимости
        self.libs_dirs = libs_dirs or [
            os.path.join(cwd, "bin", "lib"),
            os.path.join(cwd, "lib"),
            os.path.join(cwd, "bin"),
            cwd
        ]

        self.debug = debug

        # состояния интерпретатора
        self.imported: List[str] = []         # короткие имена импортированных модулей (short)
        self.loaded_paths: set = set()        # реальные файлы .ic, которые уже загружены
        self.libs: Dict[str, List[Dict]] = {} # raw ASTs per namespace (namespace -> list of ASTs)
        self.functions: Dict[str, Dict[str, Dict]] = {}  # namespace -> { fname: func_node }
        self.vars: Dict[str, Dict[str, Any]] = {}        # global variables store

        # ANSI colors
        self.ANSI = {
            "black":"\u001b[30m","red":"\u001b[31m","green":"\u001b[32m",
            "yellow":"\u001b[33m","blue":"\u001b[34m","magenta":"\u001b[35m",
            "cyan":"\u001b[36m","white":"\u001b[37m","reset":"\u001b[0m"
        }

    # -------------------------
    #  Небольшие утилиты
    # -------------------------
    def _dbg(self, *args, **kwargs):
        if self.debug:
            print("[dbg]", *args, **kwargs)

    def _norm_parts(self, name: str) -> List[str]:
        parts = re.split(r"[./\\]+", name.strip())
        return [p for p in parts if p]

    # -------------------------
    #  Поиск и загрузка модулей
    # -------------------------
    def _find_paths_for_module(self, name: str) -> List[str]:
        """
        Найти все .ic пути для заданного имени модуля.
        Поддерживает записи: 'std', 'bin.std', 'bin/std', 'bin/std/print'
        Возвращает упорядоченный список файлов, который можно загрузить.
        """
        parts = self._norm_parts(name)
        if not parts:
            return []

        last = parts[-1]
        candidates: List[str] = []
        self._dbg("find_paths_for_module:", name, "-> parts:", parts, "libs_dirs:", self.libs_dirs)

        for base in self.libs_dirs:
            if not os.path.isdir(base):
                self._dbg("skip non-dir base:", base)
                continue

            # 1) exact file: base/.../parts.ic
            exact_file = os.path.join(base, *parts) + ".ic"
            if os.path.exists(exact_file):
                self._dbg("found exact file:", exact_file)
                candidates.append(exact_file)
                # continue searching other bases to collect all matches

            # 2) folder exactly base/.../parts -> collect all .ic inside (recursively)
            folder = os.path.join(base, *parts)
            if os.path.isdir(folder):
                self._dbg("found folder:", folder, "-> gather .ic inside")
                for root, _, files in os.walk(folder):
                    for f in sorted(files):
                        if f.endswith(".ic"):
                            p = os.path.join(root, f)
                            candidates.append(p)

            # 3) walk base and find any folder name == last or file named last.ic
            for root, _, files in os.walk(base):
                # folder named last
                if os.path.basename(root) == last:
                    for f in files:
                        if f.endswith(".ic"):
                            p = os.path.join(root, f)
                            candidates.append(p)
                # file named last.ic somewhere
                for f in files:
                    if f == last + ".ic":
                        p = os.path.join(root, f)
                        candidates.append(p)

        # dedupe preserving order
        out: List[str] = []
        seen = set()
        for p in candidates:
            if p not in seen:
                seen.add(p)
                out.append(p)
        self._dbg("module paths candidates:", out)
        return out

    def load_lib(self, path: str) -> bool:
        """
        Загружает один .ic файл (JSON AST) и регистрирует функции под namespace.
        Нормализация namespace: если parent folder not in ('bin','lib','libs'), используем parent.
        Иначе используем basename(file).
        """
        path = os.path.abspath(path)
        if path in self.loaded_paths:
            self._dbg("already loaded path, skip:", path)
            return True

        if not os.path.exists(path):
            print(f"[interp] lib not found: {path}", file=sys.stderr)
            return False

        try:
            with open(path, "r", encoding="utf-8") as f:
                ast = json.load(f)
        except Exception as e:
            print(f"[interp] failed to read {path}: {e}", file=sys.stderr)
            return False

        parts = path.replace("\\", "/").split("/")
        fname = os.path.splitext(parts[-1])[0]
        namespace = fname
        if len(parts) >= 2:
            parent = parts[-2]
            if parent.lower() not in ("bin", "lib", "libs"):
                namespace = parent

        self._dbg(f"registering lib path={path} as namespace='{namespace}'")
        self.libs.setdefault(namespace, []).append(ast)

        # рекурсивно собираем все функции (включая функции внутри классов)
        funcs: Dict[str, Dict] = {}
        def collect(body):
            for node in body:
                if not isinstance(node, dict):
                    continue
                if node.get("type") == "Create":
                    tag = node.get("tag")
                    if tag == "func":
                        funcs[node.get("name")] = node
                    elif tag == "class":
                        collect(node.get("body", []))
        collect(ast.get("body", []))

        # merge into namespace functions
        self.functions.setdefault(namespace, {}).update(funcs)

        self.loaded_paths.add(path)
        print(f"[interp] loaded {namespace}")
        return True

    def load_module(self, name: str):
        """
        Public: загрузить модуль по имени 'std'/'bin.std'/'bin/std'/'bin/std/print'
        Добавляет короткое имя (последний сегмент) в self.imported.
        """
        parts = self._norm_parts(name)
        if not parts:
            self._dbg("load_module: bad name:", name)
            return

        short = parts[-1]
        if short in self.imported:
            self._dbg("module short already imported:", short)
            return

        paths = self._find_paths_for_module(name)
        if not paths:
            print(f"[interp] module '{name}' not found in {self.libs_dirs}", file=sys.stderr)
            return

        for p in paths:
            self.load_lib(p)

        if short not in self.imported:
            self.imported.append(short)
            self._dbg("imported append short:", short)

    # -------------------------
    #  Выполнение AST
    # -------------------------
    def run(self, ast: Dict[str, Any]):
        if not ast or ast.get("type") != "Program":
            print("[interp] invalid AST (expect Program)", file=sys.stderr)
            return

        for node in ast.get("body", []):
            self.exec_node(node, None)

    def exec_node(self, node: Optional[Dict[str, Any]], local_env: Optional[Dict[str, Any]]):
        if node is None:
            return None

        t = node.get("type")
        self._dbg("exec_node:", t, "node:", node)

        # Directive (includes #load and possibly #if in old parser forms)
        if t == "Directive":
            text = node.get("text", "").strip()
            # #load directive
            if text.startswith("#load"):
                m = re.match(r"#load\s+([A-Za-z0-9_./\\-]+);?", text)
                if m:
                    self.load_module(m.group(1))
                return None

            # other directives can be processed by exec_directive_text (regex libs)
            return self.exec_directive_text(text)

        # Include node (from parser)
        if t == "Include":
            name = node.get("name")
            if name:
                # allow both "bin/std" and "bin.std" etc.
                self.load_module(name)
            return None

        # Create <class>
        if t == "Create" and node.get("tag") == "class":
            mods = node.get("mods") or []
            # store class if you want (optional)
            cls_name = node.get("name")
            self._dbg("create class:", cls_name, "mods:", mods)
            # execute body if this class is main/entry
            if any(m in mods for m in ("main", "entry", "public main")):
                for stmt in node.get("body", []):
                    self.exec_node(stmt, local_env)
            return None

        # Create <func> at top-level of program
        if t == "Create" and node.get("tag") == "func":
            fname = node.get("name")
            self.functions.setdefault("__main__", {})[fname] = node
            self._dbg("registered function in __main__:", fname)
            return None

        # If node (produced by parser)
        if t == "If":
            cond = node.get("cond") or {}
            cond_val = self.eval_condition(cond, local_env)
            self._dbg("If cond evaluated to:", cond_val)
            if cond_val:
                for stmt in node.get("then", []):
                    self.exec_node(stmt, local_env)
            else:
                for stmt in node.get("else", []):
                    self.exec_node(stmt, local_env)
            return None

        # Write node
        if t == "write":
            vals = [self.eval_expr(e, local_env) for e in node.get("exprs", [])]


            color = None


            if vals and isinstance(vals[-1], str) and vals[-1].lower() in self.ANSI:
                color = vals[-1].lower()
                vals = vals[:-1]


            out = " ".join(str(x) for x in vals)
            if color:
                print(self.ANSI.get(color, "") + out + self.ANSI["reset"])
            else:
                print(out)
            return None




        # Input node
        if t == "Input":
            vals = [self.eval_expr(e, local_env) for e in node.get("exprs", [])]
            prompt = " ".join(str(x) for x in vals) if vals else ""
            res = input(prompt)
            return res

        # VarDecl
        if t == "VarDecl":
            self.vars[node.get("name")] = {"type": node.get("varType"), "value": node.get("value")}
            return None

        # Assignment
        if t == "Assignment":
            name = node.get("name")
            val = node.get("value")

            if isinstance(val, dict) and val.get("type") == "DirectiveValue":
                res = self.exec_directive_text(val.get("text"))
                self.vars[name]["value"] = res
            elif val.get("type") == "func":
                self.run(val.get("value"))
            else:
                self.vars[name]["value"] = self.eval_expr(val, local_env)
            return None

        # Call
        if t == "Call":
            return self.exec_call(node, local_env)

        # Fallback
        self._dbg("exec_node: unknown node type or not handled:", t)
        return None

    # -------------------------
    #  Evaluate condition helper
    # -------------------------
    def eval_condition(self, cond_node: Optional[Dict[str, Any]], local_env: Optional[Dict[str, Any]]):
        """
        cond_node typically is {"type":"Raw","value":"0 == 0"} or similar.
        For simplicity we evaluate basic comparisons using eval in a restricted namespace.
        """
        if not cond_node:
            return False
        ctype = cond_node.get("type")
        if ctype in ("Raw", "Literal"):
            src = cond_node.get("value")
            # if literal that is boolean-like
            if isinstance(src, bool):
                return bool(src)
            if isinstance(src, (int, float)):
                return bool(src)
            if isinstance(src, str):
                s = src.strip()
                try:
                    # restrict globals and locals for eval
                    return bool(eval(s, {"__builtins__": {}}, {}))
                except Exception as e:
                    self._dbg("eval_condition eval failed:", s, "error:", e)
                    # fallback: simple equality parse "a == b" only
                    m = re.match(r'^\s*(.+?)\s*(==|!=|>|<|>=|<=)\s*(.+?)\s*$', s)
                    if m:
                        Ls, op, Rs = m.group(1).strip(), m.group(2), m.group(3).strip()
                        L = self._try_eval_simple_literal(Ls)
                        R = self._try_eval_simple_literal(Rs)
                        try:
                            if op == "==": return L == R
                            if op == "!=": return L != R
                            if op == ">": return L > R
                            if op == "<": return L < R
                            if op == ">=": return L >= R
                            if op == "<=": return L <= R
                        except Exception:
                            return False
                    return False
        # unsupported cond type
        return False

    def _try_eval_simple_literal(self, s: str):
        s = s.strip()
        if s.startswith('"') and s.endswith('"'):
            return s[1:-1]
        if re.match(r'^\d+$', s):
            return int(s)
        if re.match(r'^\d+\.\d+$', s):
            return float(s)
        if s.lower() in ("true","false"):
            return s.lower() == "true"
        return s

    # -------------------------
    #  Вызов функции
    # -------------------------
    def exec_call(self, node: Dict[str, Any], caller_env: Optional[Dict[str, Any]]):
        lib = node.get("lib")   # maybe None or 'std'
        name = node.get("name")
        args_nodes = node.get("args", []) or []
        args = [self.eval_expr(a, caller_env) for a in args_nodes]

        candidates: List[tuple] = []

        # If lib specified, search preferentially in that namespace
        if lib:
            if lib in self.functions and name in self.functions[lib]:
                candidates.append((lib, self.functions[lib][name]))
            # also allow file-base or parent folder namespaces
            for ns, funcs in self.functions.items():
                if ns == lib or ns.endswith(lib):
                    if name in funcs:
                        candidates.append((ns, funcs[name]))
            # also check __main__
            if name in self.functions.get("__main__", {}):
                candidates.append(("__main__", self.functions["__main__"][name]))
        else:
            # no lib: search __main__, imported namespaces, then any namespace
            if name in self.functions.get("__main__", {}):
                candidates.append(("__main__", self.functions["__main__"][name]))
            for imp in self.imported:
                if name in self.functions.get(imp, {}):
                    candidates.append((imp, self.functions[imp][name]))
            for ns, funcs in self.functions.items():
                if name in funcs:
                    candidates.append((ns, funcs[name]))

        if not candidates:
            print(f"[interp] func node missing for {name}", file=sys.stderr)
            return None

        ns, func_node = candidates[0]
        self._dbg("exec_call: chosen", ns, name)

        # prepare parameter names (parser stores params like ["str","s", ...])
        param_tokens = func_node.get("params") or []
        pnames = []
        i = 0
        while i < len(param_tokens) - 1:
            pnames.append(param_tokens[i+1])
            i += 2

        local = {}
        for i, pn in enumerate(pnames):
            local[pn] = args[i] if i < len(args) else None

        ret = None
        for stmt in func_node.get("body", []):
            stype = stmt.get("type")
            if stype == "Write":
                # substitute params
                new_exprs = []
                for e in stmt.get("exprs", []):
                    if e.get("type") == "Identifier" and e.get("value") in local:
                        new_exprs.append({"type":"Literal","value": local[e.get("value")]})
                    else:
                        new_exprs.append(e)
                self.exec_node({"type":"Write","exprs": new_exprs}, local)
            elif stype == "Input":
                new_exprs = []
                for e in stmt.get("exprs", []):
                    if e.get("type") == "Identifier" and e.get("value") in local:
                        new_exprs.append({"type":"Literal","value": local[e.get("value")]})
                    else:
                        new_exprs.append(e)
                res = self.exec_node({"type":"Input","exprs": new_exprs}, local)
                ret = res
            elif stype == "Directive":
                txt = stmt.get("text","")
                if txt.startswith("#return") or txt.startswith("#retern"):
                    inner = txt.split(None,1)[1] if len(txt.split(None,1))>1 else ""
                    inner = inner.rstrip(";").strip()
                    # literal
                    if inner.startswith('"') and inner.endswith('"'):
                        return inner[1:-1]
                    if re.match(r'^\d+$', inner):
                        return int(inner)
                    if inner in local:
                        return local[inner]
                    if inner in self.vars:
                        return self.vars[inner]["value"]
                    return inner
                else:
                    self.exec_directive_text(txt)
            else:
                # any nested node
                self.exec_node(stmt, local)

        return ret

    # -------------------------
    #  Evaluate expressions
    # -------------------------
    def eval_expr(self, expr: Optional[Dict[str, Any]], local_env: Optional[Dict[str, Any]] = None):
        """
        Всегда возвращает чистое значение (int, str, bool, float и т.п.).
        Если выражение — идентификатор переменной, возвращает self.vars[name]["value"].
        Никогда не возвращает словари AST.
        """



        if expr is None:
            return None

        et = expr.get("type")
        val = expr.get("value")


        # --- Literal ---
        if et == "Literal":
            # если строка в кавычках — снять кавычки
            if isinstance(val, str) and val.startswith('"') and val.endswith('"'):
                return val[1:-1]
            return val

        # --- Identifier ---
        if et == "Identifier":
            name = val
            # сначала локальные переменные
            if local_env and name in local_env:
                v = local_env[name]
                return v["value"]["value"]
            # потом глобальные
            if name in self.vars:
                v = self.vars[name]
                return v["value"]["value"]
            return None  # если не нашли — возвращаем None

        # --- BinaryExpr ---
        if et == "BinaryExpr":
            left = self.eval_expr(expr.get("left"), local_env)
            right = self.eval_expr(expr.get("right"), local_env)
            op = expr.get("op")
            try:
                if op == "+": return left + right
                if op == "-": return left - right
                if op == "*": return left * right
                if op == "/": return left / right
            except Exception:
                return f"{left}{right}"
            return None

        # --- Raw ---
        if et == "Raw":
            s = str(val).strip()

            # строка
            if s.startswith('"') and s.endswith('"'):
                return s[1:-1]

            # число
            if re.match(r'^\d+(\.\d+)?$', s):
                return float(s) if '.' in s else int(s)

            # bool
            if s.lower() in ("true", "false"):
                return s.lower() == "true"

            # переменная
            if local_env and s in local_env:
                v = local_env[s]
                return v["value"] if isinstance(v, dict) and "value" in v else v
            if s in self.vars:
                v = self.vars[s]
                return v["value"] if isinstance(v, dict) and "value" in v else v

            return s  # просто строка

        # --- fallback ---
        if isinstance(val, dict) and "value" in val:
            return val["value"]


    # -------------------------
    #  Directives (regex-based / custom)
    # -------------------------
    def exec_directive_text(self, text: str):
        """
        Hook for directive processing. Currently a placeholder but not silent:
        - can be extended to run regex-based directives from loaded libraries (we left hook).
        """
        # For now we simply return None (no effect). But print debug info.
        self._dbg("exec_directive_text called:", text)
        return None

# -------------------------
#  CLI runner for quick tests
# -------------------------
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Run AST (.ic JSON) with interpreter")
    parser.add_argument("file", nargs="?", help="path to .ic JSON file")
    parser.add_argument("--debug", action="store_true", help="enable debug output")
    args = parser.parse_args()

    if not args.file:
        print("Usage: python main_interpreter.py <program.ic>")
        sys.exit(0)

    if not os.path.exists(args.file):
        print("file not found:", args.file)
        sys.exit(1)

    with open(args.file, "r", encoding="utf-8") as f:
        ast = json.load(f)

    intr = Interpreter(debug=args.debug)
    intr.run(ast)
