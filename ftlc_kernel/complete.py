"""Member completion: `v.` + Tab.

FTLC has no completion mode, but it reports every bad member of a program in one run. So the engine asks about many
names at once, `r.push_back(); r.zip(); ...`, and those FTLC does not reject are the members. It only checks that
program, nothing runs. This file does the text part: what stands before the dot, where the questions go, which names
to ask about.
"""
from __future__ import annotations
import re
from dataclasses import dataclass
from .split import BUILTIN, CONTROL, SPEC, Incomplete, lex

WORD = re.compile(r"[^\W\d]\w*\Z")
OPENER = {")": "(", "]": "[", "}": "{"}
# FTLC has the standard library built in, without header text to read names from.
STD = """
and_then any append append_range assign assign_range at back bad base before_begin begin bucket bucket_count bucket_size
c_str capacity cbegin cbefore_begin cend clear clock close code column compare compare_exchange_strong compare_exchange_weak
contains copy copyfmt count crbegin crend data denorm_min detach elapsed emplace emplace_after emplace_back emplace_front emplace_hint empty
end ends_with eof equal_range erase erase_after error error_or exceptions exchange exists expired extension extent extents extract
fail fetch_add fetch_and fetch_or fetch_sub fetch_xor file_name filename fill find find_first_not_of find_first_of
find_last_not_of find_last_of first flags flip flush format front function_name gcount get get_allocator get_deleter get_future
get_id get_stop_source get_stop_token getline good has_extension has_filename has_parent_path has_value hash_function hours
ignore imag imbue index insert insert_after insert_or_assign insert_range is_absolute is_lock_free is_open is_relative
join joinable key_comp key_eq keys last length lexically_normal line load load_factor lock lock_shared lower_bound make_preferred
mapping max max_load_factor max_size merge message min minutes mutex name native native_handle notify_all notify_one open
or_else owner_before owns_lock parent_path peek pop pop_back pop_front position precision prefix prepend_range push push_back
push_front push_range put putback rank rbegin rdbuf rdstate read real regular rehash release remove remove_extension remove_filename
remove_if remove_prefix remove_suffix rend replace replace_extension replace_filename request_stop reserve reset resize
resize_and_overwrite reverse rfind root_path second seconds seed seekg seekp set set_exception set_value setf setstate share
shrink_to_fit size size_bytes sort splice splice_after starts_with stem stop_possible stop_requested store str stride string
subseconds subspan substr suffix swap swap_ranges sync target target_type tellg tellp test tie time_since_epoch to_string to_ullong
to_ulong top transform transform_error try_acquire try_emplace try_lock try_lock_for try_lock_shared try_lock_until type
unget unique unlock unlock_shared unsetf upper_bound use_count valid value value_comp value_or valueless_by_exception values
view wait wait_for wait_until what width write
""".split()

# Keywords are not names, and asking about one can end the block the questions are in.
NOT_MEMBERS = CONTROL | BUILTIN | SPEC | set("struct class union enum namespace template using typedef operator public private protected "
                                             "static_assert concept requires auto decltype alignas and or bitand bitor xor compl "
                                             "not_eq and_eq or_eq xor_eq export typeid co_await".split())


def receiver(code: str, pos: int):
    """For a cursor after `expr.` or `expr->` and maybe the start of a name: (tokens before the expression,
    the expression, `.` or `->`, where the name starts). None anywhere else."""
    word = WORD.search(code, 0, pos)
    at = word.start() if word else pos
    # Preprocessor lines are no part of a statement. Blanked in place, so offsets stay valid.
    text = re.sub(r"^[ \t]*#(?:[^\n\\]|\\.|\\\n)*", lambda m: re.sub(r"[^\n]", " ", m.group()), code[:at], flags=re.M)
    try: t = lex(text)
    except Incomplete: return None                       # inside a comment
    if len(t) < 2 or t[-1].s not in (".", "->") or code[t[-1].end:at].strip(): return None

    def back(i):
        """Index of the bracket that opens what t[i] closes, or -1."""
        shut, open_ = t[i].s, OPENER.get(t[i].s, "<")
        n = 0
        while i >= 0:
            if t[i].kind == "op": n += (t[i].s == shut) - (t[i].s == open_)
            if shut == ">" and t[i].s in (";", "{", "}"): return -1
            if not n: return i
            i -= 1
        return -1

    i = len(t) - 2
    while True:
        while i >= 0 and t[i].s in (")", "]", "}", ">") and t[i].kind == "op":   # a call, an index, T{...}, f<T>
            s, i = t[i].s, back(i)
            if i < 0: return None
            p = t[i - 1] if i else None
            before = p and (p.kind == "id" and (p.s not in CONTROL or p.s.endswith("_cast") or p.s == "this") or p.s in (")", "]", "}", ">"))
            if not before:
                if s != ")": return None                 # a lambda or a braced list
                break                                    # (expr).
            i -= 1
        else:
            if i < 0 or t[i].kind not in ("id", "str", "lit"): return None
            if t[i].kind == "id" and t[i].s in CONTROL and t[i].s != "this" and not t[i].s.endswith("_cast"): return None
        if i and t[i - 1].s in (".", "->", "::") and t[i].kind == "id":
            if t[i - 1].s == "::" and (i < 2 or t[i - 2].kind != "id" and t[i - 2].s != ">"):
                i -= 1                                   # ::name
                break
            i -= 2
            continue
        break
    expr = " ".join(x.s for x in t[i:-1])
    return None if "\n" in expr else (t[:i], expr, t[-1].s, at)


@dataclass
class Level:
    """An open bracket. Statements can stand in a block; elsewhere, as in f(a, b., they cannot."""
    close: str = ""
    block: bool = True
    cls: str = ""            # the body of this class
    open: int = -1           # index of the bracket
    start: int = 0           # index of the first token of the statement that the end of the code is in
    first: int = 0           # the same, but after the finished parts of an if, for, try ...
    end: int = 0             # where the part before `first` ends in the code


def place(code: str, t: list) -> tuple[str, str]:
    """Text to put before and after a block of statements, so that the block sees the names visible after tokens `t`:
    the code up to the last finished statement, then what closes the brackets still open."""
    levels = [Level()]

    def finished(k):
        top = levels[-1]
        top.first, top.end = k + 1, t[k].end
        if k + 1 >= len(t) or t[k + 1].s not in ("else", "catch"): top.start = k + 1

    for k, x in enumerate(t):
        if x.kind != "op": continue
        top = levels[-1]
        if x.s in ("(", "["): levels.append(Level(")" if x.s == "(" else "]", False, "", k, k + 1, k + 1, x.end))
        elif x.s == "{":
            head = [y.s for y in t[top.start:k]]
            named = next((i for i, w in enumerate(head) if w in ("struct", "class", "union")), -1)
            cls = head[named + 1] if top.block and 0 <= named < len(head) - 1 and "(" not in head and "=" not in head and "enum" not in head else ""
            block = top.block and top.first == k or bool(cls) or "->" in head or "namespace" in head \
                or t[k - 1].s in (")", "]", "const", "noexcept", "override", "final", "mutable", "else", "do", "try")
            levels.append(Level("}", block, cls, k, k + 1, k + 1, x.end))
        elif x.s == ";": finished(k)
        elif x.s in OPENER and len(levels) > 1:
            levels.pop()
            if not levels[-1].block: continue
            if top.block: finished(k)
            elif x.s == ")" and top.open and t[top.open - 1].s in ("if", "for", "while", "switch", "catch", "constexpr"):
                levels[-1].first, levels[-1].end = k + 1, x.end      # its statement goes on
    inner = None
    while not levels[-1].block: inner = levels.pop()
    end, edits, extra = levels[-1].end, [], {}
    if inner and inner.first > inner.open + 1 and t[inner.open - 1].s == "for":     # for (int i = 0; i < v.
        end = inner.end
        edits.append((t[inner.open - 1].at, t[inner.open].end, "{"))
        extra[len(levels)] = "}"
    # FTLC does not check a member function that nothing uses, so this one gets a name of its own and a use.
    for i in range(1, len(levels) - 1):
        a, f = levels[i], levels[i + 1]
        head = t[a.start:f.open]
        names = [x.s for x in head]
        if not a.cls or f.cls or "(" not in names or "template" in names: continue
        b = names.index("(")
        depth = 0
        for e in range(b, len(names)):
            depth += (names[e] == "(") - (names[e] == ")")
            if not depth: break
        const = " const" if names[e + 1:e + 2] == ["const"] else ""
        static = "static " if "static" in names[:b] else ""
        edits.append((head[0].at, t[f.open].at, f"{static}void jup_ask{code[head[b].at:head[e].end]}{const} "))
        extra[i + 1] = f"static inline auto jup_use = &{a.cls}::jup_ask;"
    # FTLC does not check access inside a lambda, which is where the kernel puts statements. A function hides private members.
    s = levels[0].start
    if s >= len(t) or t[s].at >= end or t[s].s in ("{", "if", "for", "while", "do", "switch", "try"):
        at = t[s].at if s < len(t) and t[s].at < end else end
        edits.append((at, at, "void jup_ask_here() {"))
        extra[0] = "}"
    head = code[:end]
    for a, b, text in sorted(edits, key=lambda e: e[:2], reverse=True): head = head[:a] + text + head[b:]
    tail = extra.get(len(levels), "")
    for i in range(len(levels) - 1, -1, -1):
        x = levels[i]
        if x.close: tail += x.close + (";" if x.close == "}" else "")
        tail += extra.get(i, "")
    return head, tail
