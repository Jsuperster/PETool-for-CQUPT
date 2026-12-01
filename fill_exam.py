# -*- coding: utf-8 -*-
"""
体育题库 · 自动选答助手(仅用于你自己的账号 / 线上练习页面)

体验:
  启动脚本 -> 自动开浏览器 -> 你在窗口里登录一次(脚本不碰你的账号密码)
  -> 脚本检测到题目后自动点选 -> 停住不提交 -> 你手动点提交。

不会:提交试卷 / 处理账号密码 / 上传数据。
登录态会保存在本目录的 browser_profile 里,下次运行通常免登录。
"""

import argparse
import difflib
import getpass
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

PORTAL_URL = "http://172.20.2.227/home"

# Windows 控制台常见非 UTF-8 编码,统一改成 UTF-8,避免中文打印崩溃
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


# =========================================================================
# 一、题库解析
# =========================================================================

QUESTION_HEADERS = {"题目", "题干", "问题", "试题", "题目内容", "内容", "question", "stem"}
ANSWER_HEADERS = {"答案", "正确答案", "标准答案", "参考答案", "answer", "key"}
TYPE_HEADERS = {"题型", "类型", "题目类型", "type"}
OPTION_HEADER_RE = re.compile(r"^(选项|option)\s*([a-h])$")


def norm_header(v):
    s = unicodedata.normalize("NFKC", str(v)).strip().lower()
    s = re.sub(r"\s+", "", s)
    s = s.replace("（", "(").replace("）", ")").replace(":", "").replace("：", "")
    s = s.replace("(", "").replace(")", "")
    return s


def norm(s):
    """题干/选项归一化,用于匹配。"""
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", str(s)).strip()
    s = re.sub(r"^\s*(第\s*\d+\s*题|[（(]?\s*\d+\s*[)）.．、]?)\s*", "", s)
    # 在线试卷常在题号后附带“（2分）”，题库通常没有这段。
    s = re.sub(r"^\s*[（(]\s*\d+(?:\.\d+)?\s*分\s*[)）]\s*", "", s)
    s = re.sub(r"\s+", "", s)
    s = (s.replace("（", "(").replace("）", ")")
           .replace("，", ",").replace("。", ".")
           .replace("：", ":").replace("；", ";")
           .replace("“", '"').replace("”", '"')
           .replace("‘", "'").replace("’", "'"))
    return s.lower()


def detect_header(row):
    cm = {"question": None, "answer": None, "type": None, "options": {}}
    for ci, val in enumerate(row):
        if val is None:
            continue
        h = norm_header(val)
        if not h:
            continue
        if cm["question"] is None and (
            h in QUESTION_HEADERS
            or "题干" in h
            or ("题目" in h and "分" not in h and "答案" not in h and "类型" not in h)
        ):
            cm["question"] = ci
            continue
        if cm["answer"] is None and (h in ANSWER_HEADERS or "答案" in h):
            cm["answer"] = ci
            continue
        if cm["type"] is None and (h in TYPE_HEADERS or "题型" in h):
            cm["type"] = ci
            continue
        m = OPTION_HEADER_RE.match(h)
        if m:
            cm["options"][m.group(2).upper()] = ci
            continue
        if len(h) == 1 and h in "abcdefgh":
            cm["options"][h.upper()] = ci
            continue
    if cm["question"] is not None and cm["answer"] is not None:
        return cm
    return None


JUDGE_TRUE = {"对", "正确", "√", "是", "t", "true", "yes", "y", "right", "1"}
JUDGE_FALSE = {"错", "错误", "×", "否", "f", "false", "no", "n", "wrong", "0"}


def parse_answer(raw, opt_texts, qtype):
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    qtype_s = str(qtype) if qtype is not None else ""
    sn = norm(s)

    is_judge = ("判断" in qtype_s) or re.fullmatch(
        r"(对|错|正确|错误|√|×|T|F|True|False|true|false)", s
    ) is not None
    if is_judge:
        value = None
        if sn in JUDGE_TRUE:
            value = True
        elif sn in JUDGE_FALSE:
            value = False
        elif re.fullmatch(r"[ab]", sn):
            value = (sn == "a")
        if value is not None:
            return {"kind": "judge", "value": value}

    # 兼容 ACD、A/B/C、A，B，C、A B C 等常见答案写法。
    compact_letters = re.sub(r"[\s,，;；、/|+]+", "", s).upper()
    if re.fullmatch(r"[A-H]{1,8}", compact_letters):
        return {
            "kind": "letters",
            "letters": list(dict.fromkeys(compact_letters)),
            "option_texts": opt_texts,
        }

    if opt_texts:
        sn2 = norm(s)
        for L, t in opt_texts.items():
            tn = norm(t)
            if tn and (tn == sn2 or sn2 in tn or tn in sn2):
                return {"kind": "letters", "letters": [L], "option_texts": opt_texts}

    parts = [p.strip() for p in re.split(r"[;；,，、/|]+", s) if p.strip()]
    return {"kind": "text", "texts": parts if parts else [s]}


def build_record(row, cm):
    def get(ci):
        return row[ci] if ci is not None and ci < len(row) else None

    q = get(cm["question"])
    if q is None or str(q).strip() == "":
        return None
    ans = get(cm["answer"])
    qtype = get(cm["type"]) if cm.get("type") is not None else None
    opt_texts = {}
    for L, ci in cm["options"].items():
        v = get(ci)
        if v is not None and str(v).strip() != "":
            opt_texts[L] = str(v).strip()
    entry = parse_answer(ans, opt_texts, qtype)
    if entry is None:
        return None
    entry["question"] = str(q).strip()
    entry["qtype"] = str(qtype) if qtype is not None else ""
    return entry


class Bank:
    def __init__(self, records):
        self.records = records
        self.exact = {}
        for r in records:
            k = norm(r["question"])
            if k and k not in self.exact:
                self.exact[k] = r
        self.keys = list(self.exact.keys())
        self.count = len(self.exact)
        self.duplicate_count = len(records) - self.count

    def find_detail(self, stem, cutoff=0.84, ambiguity_gap=0.025):
        """返回 (记录, 匹配方式, 相似度)。模糊结果过近时拒绝自动作答。"""
        k = norm(stem)
        if not k:
            return None, "empty", 0.0
        if k in self.exact:
            return self.exact[k], "exact", 1.0

        contained = [key for key in self.keys if len(key) >= 8 and (key in k or k in key)]
        if contained:
            ranked_contains = sorted(
                ((difflib.SequenceMatcher(None, k, key).ratio(), key) for key in contained),
                reverse=True,
            )
            if (
                len(ranked_contains) > 1
                and ranked_contains[0][0] - ranked_contains[1][0] < ambiguity_gap
            ):
                return None, "ambiguous-contains", ranked_contains[0][0]
            _, key = ranked_contains[0]
            return self.exact[key], "contains", 0.98

        ranked = sorted(
            ((difflib.SequenceMatcher(None, k, key).ratio(), key) for key in self.keys),
            reverse=True,
        )
        if not ranked or ranked[0][0] < cutoff:
            score = ranked[0][0] if ranked else 0.0
            return None, "below-cutoff", score
        if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < ambiguity_gap:
            return None, "ambiguous", ranked[0][0]
        score, key = ranked[0]
        return self.exact[key], "fuzzy", score

    def find(self, stem):
        record, _, _ = self.find_detail(stem)
        return record


def load_bank(path):
    try:
        import openpyxl
    except ImportError:
        print("[错误] 缺少 openpyxl,请先执行: pip install openpyxl")
        sys.exit(1)

    if not os.path.isfile(path):
        print(f"[错误] 题库文件不存在: {path}")
        sys.exit(1)

    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as e:
        print(f"[错误] 无法读取题库: {e}")
        sys.exit(1)
    records = []
    try:
        for ws in wb.worksheets:
            rows = ws.iter_rows(values_only=True)
            colmap = None
            for i, row in enumerate(rows):
                if i < 20:
                    cm = detect_header(row)
                    if cm:
                        colmap = cm
                        break
                else:
                    break
            if colmap is None:
                print(f"[跳过] 工作表《{ws.title}》未识别到表头(需要同时有'题目'和'答案'列)")
                continue

            cnt = 0
            # 表头之后已经由迭代器自然停在下一行，无需把整张表读进内存。
            for row in rows:
                rec = build_record(row, colmap)
                if rec:
                    records.append(rec)
                    cnt += 1
            opt_desc = ",".join(sorted(colmap["options"])) or "无(答案靠字母/文本)"
            print(f"[题库] 《{ws.title}》: {cnt} 题 | 题目列#{colmap['question']} "
                  f"答案列#{colmap['answer']} 选项列[{opt_desc}]")
    finally:
        wb.close()

    if not records:
        print("\n[错误] 一道题都没解析出来。请运行 --inspect 查看表头。")
    bank = Bank(records)
    if bank.duplicate_count:
        print(f"[提示] 有 {bank.duplicate_count} 条重复题干，匹配时采用首次出现的答案。")
    return bank


# =========================================================================
# 二、页面交互(Playwright)
# =========================================================================

EXTRACT_JS = r"""
() => {
  // ---------- 首选:Element UI(el-radio-group / el-checkbox-group) ----------
  const groups = Array.from(document.querySelectorAll('.el-radio-group, .el-checkbox-group'));
  if (groups.length) {
    const out = [];
    let gi = 0;
    for (const g of groups) {
      // 找"只包含一个 .question-content"的最小祖先作为本题容器
      let container = g.parentElement;
      let contentEl = null;
      while (container) {
        const c = container.querySelectorAll('.question-content').length;
        if (c === 1) { contentEl = container.querySelector('.question-content'); break; }
        if (c > 1) break;
        container = container.parentElement;
      }
      const stem = contentEl ? (contentEl.innerText || '').replace(/\s+/g, ' ').trim() : '';
      const isCb = g.classList.contains('el-checkbox-group');
      const optEls = Array.from(g.querySelectorAll(isCb ? '.el-checkbox' : '.el-radio'));
      const options = [];
      optEls.forEach((opt, oi) => {
        const inp = opt.querySelector('input');
        if (!inp) return;
        const idx = gi * 1000 + oi;
        inp.setAttribute('data-af-idx', String(idx));
        const lab = opt.querySelector(isCb ? '.el-checkbox__label' : '.el-radio__label');
        const text = lab ? (lab.innerText || '').trim() : (opt.innerText || '').trim();
        options.push({ idx: idx, text: text, value: inp.value || '', checked: !!inp.checked });
      });
      out.push({ name: '', type: isCb ? 'checkbox' : 'radio', stem: stem, options: options });
      gi++;
    }
    return out;
  }

  // ---------- 回退:通用结构(按 name 分组) ----------
  const inputs = Array.from(document.querySelectorAll('input[type=radio], input[type=checkbox]'));
  inputs.forEach((inp, i) => inp.setAttribute('data-af-idx', String(i)));
  const map = new Map();
  inputs.forEach((inp, i) => {
    const key = inp.name ? ('n:' + inp.name) : ('i:' + i);
    if (!map.has(key)) map.set(key, []);
    map.get(key).push(inp);
  });
  function optionText(inp) {
    if (inp.id) {
      const esc = (window.CSS && CSS.escape) ? CSS.escape(inp.id) : inp.id;
      const l = document.querySelector('label[for="' + esc + '"]');
      if (l && l.innerText && l.innerText.trim()) return l.innerText.trim();
    }
    const ll = inp.closest('label');
    if (ll && ll.innerText && ll.innerText.trim()) return ll.innerText.trim();
    let p = inp.parentElement;
    for (let k = 0; k < 3 && p; k++) {
      const t = (p.innerText || '').trim();
      if (t) return t;
      p = p.parentElement;
    }
    return (inp.value || '').trim();
  }
  const out = [];
  for (const [, arr] of map) {
    let anc = arr[0].parentElement;
    while (anc && !arr.every(x => anc.contains(x))) anc = anc.parentElement;
    const options = arr.map(inp => ({
      idx: parseInt(inp.getAttribute('data-af-idx'), 10),
      text: optionText(inp),
      value: inp.value || '',
      checked: !!inp.checked
    }));
    let stem = anc ? (anc.innerText || '') : '';
    for (const o of options) { if (o.text) stem = stem.split(o.text).join('  '); }
    stem = stem.replace(/\s+/g, ' ').trim();
    out.push({ name: arr[0].name || '', type: arr[0].type, stem: stem, options: options });
  }
  return out;
}
"""

SET_OPTION_JS = r"""
({idx, desired}) => {
  const inp = document.querySelector('input[data-af-idx="' + idx + '"]');
  if (!inp) return { ok: false, changed: false, reason: 'not-found' };
  if (inp.disabled) return { ok: false, changed: false, reason: 'disabled' };
  const before = !!inp.checked;
  if (before === desired) {
    return { ok: true, changed: false, checked: before, reason: 'already-correct' };
  }
  let lbl = null;
  if (inp.id) {
    const esc = (window.CSS && CSS.escape) ? CSS.escape(inp.id) : inp.id;
    lbl = document.querySelector('label[for="' + esc + '"]');
  }
  if (!lbl) lbl = inp.closest('label');
  const target = lbl || inp;
  try { target.scrollIntoView({ block: 'center' }); } catch (e) {}
  target.click();
  const after = !!inp.checked;
  return {
    ok: after === desired,
    changed: before !== after,
    checked: after,
    reason: after === desired ? 'changed' : 'click-not-applied'
  };
}
"""


def best_match(target, candidates, cutoff=0.6):
    best_i, best_r = None, 0.0
    for i, c in enumerate(candidates):
        if not c:
            continue
        if c == target:
            return i
        r = difflib.SequenceMatcher(None, target, c).ratio()
        if target and (target in c or c in target):
            r = max(r, 0.85)
        if r > best_r:
            best_r, best_i = r, i
    return best_i if best_r >= cutoff else None


def judge_class(t):
    t = norm(t)
    if t in JUDGE_TRUE:
        return True
    if t in JUDGE_FALSE:
        return False
    t2 = re.sub(r"^[a-h][.、)]?", "", t)
    if t2 in JUDGE_TRUE:
        return True
    if t2 in JUDGE_FALSE:
        return False
    return None


def choose_targets(entry, options):
    n = len(options)
    onorm = [norm(o.get("text", "")) for o in options]
    targets = []

    if entry["kind"] == "letters":
        letters = entry.get("letters") or []
        opt_texts = entry.get("option_texts") or {}
        # 选项 input 的 value 若是字母(Element UI 常见 value="A/B/C/D"),优先按它对应
        val_map = {}
        for i, o in enumerate(options):
            v = str(o.get("value", "")).strip().upper()
            if re.fullmatch(r"[A-H]", v):
                val_map[v] = i
        if letters and all(L in val_map for L in letters):
            for L in letters:
                targets.append(val_map[L])
        elif opt_texts and all(L in opt_texts for L in letters):
            for L in letters:
                bi = best_match(norm(opt_texts[L]), onorm)
                if bi is not None:
                    targets.append(bi)
        else:
            for L in letters:
                i = ord(L) - ord("A")
                if 0 <= i < n:
                    targets.append(i)

    elif entry["kind"] == "judge":
        want = entry["value"]
        for i, t in enumerate(onorm):
            cls = judge_class(t)
            if cls is not None and cls == want:
                targets.append(i)
        if not targets and n == 2:
            targets.append(0 if want else 1)

    elif entry["kind"] == "text":
        for txt in entry.get("texts", []):
            bi = best_match(norm(txt), onorm, cutoff=0.55)
            if bi is not None:
                targets.append(bi)

    return sorted(set(targets))


def apply_targets(page, question, targets, delay_ms):
    """把一题设置到目标状态，重复运行也不会把多选题的正确选项取消。"""
    options = question.get("options") or []
    qtype = question.get("type")
    if not targets or any(i < 0 or i >= len(options) for i in targets):
        return {"ok": False, "changed": 0, "unchanged": 0, "failed": 1}
    if qtype == "radio" and len(targets) != 1:
        return {"ok": False, "changed": 0, "unchanged": 0, "failed": 1}

    desired_indexes = set(targets)
    # 多选题同步所有选项，可清掉旧的错误勾选；单选题只需设置正确项。
    indexes = range(len(options)) if qtype == "checkbox" else targets
    changed = unchanged = failed = 0
    for i in indexes:
        result = page.evaluate(
            SET_OPTION_JS,
            {"idx": options[i]["idx"], "desired": i in desired_indexes},
        )
        if result and result.get("ok"):
            if result.get("changed"):
                changed += 1
            else:
                unchanged += 1
        else:
            failed += 1
        page.wait_for_timeout(max(30, delay_ms))
    return {
        "ok": failed == 0,
        "changed": changed,
        "unchanged": unchanged,
        "failed": failed,
    }


def inspect_mode(bank, n=8):
    print("\n==== 题库解析预览 ====")
    for r in bank.records[:n]:
        print("-" * 60)
        print("题目:", r["question"][:100])
        print("类型:", r.get("qtype") or "(无)")
        print("解析:", {k: v for k, v in r.items() if k not in ("question", "qtype")})
    print("-" * 60)
    print(f"共可匹配 {bank.count} 道题。若题目/答案明显不对,把上面的输出发我。")


def check_dump_mode(bank, path):
    """用已保存的页面结构离线验证匹配和答案定位，不启动浏览器。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            questions = json.load(f)
    except Exception as e:
        print(f"[错误] 无法读取页面结构 {path}: {e}")
        sys.exit(1)
    if not isinstance(questions, list):
        print("[错误] 页面结构格式不正确：顶层应为题目列表。")
        sys.exit(1)

    exact = contains = fuzzy = ready = 0
    problems = []
    for number, q in enumerate(questions, 1):
        if not isinstance(q, dict):
            problems.append((number, "invalid-question", 0.0, ""))
            continue
        stem = q.get("stem", "")
        entry, method, score = bank.find_detail(stem)
        if entry is None:
            problems.append((number, method, score, stem))
            continue
        if method == "exact":
            exact += 1
        elif method == "contains":
            contains += 1
        else:
            fuzzy += 1
        targets = choose_targets(entry, q.get("options") or [])
        if targets:
            ready += 1
        else:
            problems.append((number, "answer-not-located", score, stem))

    print("\n==== 页面离线校验 ====")
    print(f"页面题目: {len(questions)}")
    print(f"可安全填答: {ready}（精确 {exact} / 包含 {contains} / 模糊 {fuzzy}）")
    if problems:
        print(f"需人工检查: {len(problems)}")
        for number, reason, score, stem in problems[:40]:
            print(f"  - 第{number}组 [{reason}, {score:.3f}] {stem[:80] or '(空题干)'}")
    else:
        print("校验通过：全部题目都能匹配并定位到答案选项。")


def discover_bank_path():
    """让 VSCode 的“运行 Python 文件”无需手工填写题库参数。"""
    script_dir = Path(__file__).resolve().parent
    downloads = Path.home() / "Downloads"
    preferred = downloads / "2023体育题库（不完全1025题）.xlsx"
    if preferred.is_file():
        return str(preferred)

    bundled = script_dir / "package_data" / "体育题库.xlsx"
    if bundled.is_file():
        return str(bundled)

    candidates = []
    for folder in (script_dir, downloads):
        if not folder.is_dir():
            continue
        candidates.extend(folder.glob("*体育*题库*.xlsx"))
        candidates.extend(folder.glob("*题库*.xlsx"))

    unique = []
    seen = set()
    for path in candidates:
        key = str(path.resolve()).lower()
        if key not in seen and not path.name.startswith("~$"):
            seen.add(key)
            unique.append(path)
    if len(unique) == 1:
        return str(unique[0])
    if len(unique) > 1:
        names = "\n".join(f"  - {p}" for p in unique)
        print(f"[错误] 找到多个可能的题库，请在启动配置中指定一个：\n{names}")
    else:
        print("[错误] 未找到体育题库 Excel 文件。")
        print("请把题库放到当前文件夹或 Downloads，文件名中包含“题库”。")
    return None


def prompt_login_credentials():
    """在终端临时读取登录信息；密码不回显，也不写入任何文件。"""
    print("\n==== 本次登录信息（仅保存在当前进程内） ====")
    username = input("统一认证码/学号（直接回车可改为浏览器手动登录）：").strip()
    if not username:
        print("已选择浏览器手动登录。")
        return None, None
    password = getpass.getpass("密码（输入时不会显示）：")
    if not password:
        print("未输入密码，已改为浏览器手动登录。")
        return None, None
    return username, password


def fill_login_form(page, username, password, captcha_provider=None):
    """识别统一认证登录页，填入本次凭据，并在需要时等待用户输入验证码。"""
    if not username or not password:
        return False
    try:
        page.wait_for_timeout(1200)
        password_box = page.locator(
            "#password:visible, input[name='passwordText']:visible, "
            "input[type='password']:visible"
        ).first
        if password_box.count() == 0:
            print("当前不是账号密码登录页，请在浏览器中手动完成登录。")
            return False

        username_box = page.locator(
            "#username, input[name='username'], input[autocomplete='username']"
        ).first
        username_box.fill(username)
        password_box.fill(password)
        # 填入页面后尽快清除调用方保存的密码引用由 run_web 负责。
        print("账号和密码已自动填入浏览器。", flush=True)

        captcha = page.locator(
            "#captcha, input[name='captcha'], input[placeholder*='验证码']"
        ).first

        def enter_visible_captcha():
            if not (captcha.count() and captcha.is_visible()):
                return True, False
            prompt = "请查看浏览器中的验证码并输入（留空则在浏览器手动登录）："
            if captcha_provider is not None:
                code = (captcha_provider(prompt) or "").strip()
            else:
                code = input(prompt).strip()
            if not code:
                print("请在浏览器中填写验证码并点击“登录”。")
                return False, False
            captcha.fill(code)
            return True, True

        can_submit, captcha_entered = enter_visible_captcha()
        if not can_submit:
            return False

        login_button = page.locator(
            "#login_submit, button:has-text('登录'), input[type='submit']"
        ).first
        if login_button.count() == 0:
            print("未识别到登录按钮，请在浏览器中手动点击“登录”。")
            return False
        login_button.click()
        print("已提交登录信息，正在等待进入考试页面……", flush=True)
        try:
            page.wait_for_url(lambda url: "authserver/login" not in url, timeout=8000)
            print("登录成功。")
            return True
        except Exception:
            # 部分情况下验证码会在第一次提交后才出现，再给用户一次输入机会。
            page.wait_for_timeout(500)
            if not captcha_entered and captcha.count() and captcha.is_visible():
                can_submit, _ = enter_visible_captcha()
                if not can_submit:
                    return False
                if not username_box.input_value():
                    username_box.fill(username)
                if not password_box.input_value():
                    password_box.fill(password)
                login_button.click()
                print("已连同验证码再次提交，正在等待登录……", flush=True)
                try:
                    page.wait_for_url(lambda url: "authserver/login" not in url, timeout=15000)
                    print("登录成功。")
                    return True
                except Exception:
                    pass
            print("暂未离开登录页：可能是验证码或账号密码有误，请在浏览器中修正后登录。")
            return False
    except Exception as e:
        print(f"自动填写登录信息失败：{e}")
        print("请直接在浏览器中手动登录，脚本仍会继续等待考试页面。")
        return False


def looks_like_exam(qs):
    """区分真正的做题页和登录页(登录页只有'记住我'复选框)。"""
    if not qs:
        return False
    radios = sum(1 for q in qs if q.get("type") == "radio")
    if radios >= 1:
        return True
    if len(qs) >= 2:
        return True
    return False


def extract_questions_from_pages(ctx, preferred_page, *, exam_host=None):
    """检查所有标签页，返回真正包含考试题目的页面。"""
    pages = []
    if preferred_page is not None:
        pages.append(preferred_page)
    for candidate in reversed(ctx.pages):
        if candidate not in pages:
            pages.append(candidate)
    for candidate in pages:
        try:
            if candidate.is_closed():
                continue
            if exam_host is not None:
                location = urlsplit(candidate.url)
                if (location.netloc != exam_host
                        or not (location.path + "/").startswith("/student/exam/")):
                    continue
            questions = candidate.evaluate(EXTRACT_JS)
            if looks_like_exam(questions):
                return candidate, questions
        except Exception:
            continue
    return preferred_page, []


def click_unique_visible(locator, page):
    visible = locator.and_(page.locator(":visible"))
    try:
        if visible.count() != 1 or not visible.is_enabled(timeout=1500):
            return False
        visible.click(timeout=1500)
    except Exception:
        return False
    return True


def wait_from_portal(ctx, page, timeout_s, portal_url, stop_event, on_status, poll_ms=500):
    """按门户和学生首页的入口导航，兼容新标签页。"""
    deadline = time.monotonic() + timeout_s
    portal = urlsplit(portal_url)
    clicked_learning = clicked_exam = False
    step = None
    while time.monotonic() < deadline:
        if stop_event is not None and stop_event.is_set():
            break
        pages = [candidate for candidate in ctx.pages if not candidate.is_closed()]
        if not pages:
            break
        if page.is_closed():
            page = pages[-1]
        page, questions = extract_questions_from_pages(ctx, page, exam_host=portal.netloc)
        if questions:
            return page, questions

        for candidate in reversed(pages):
            url = urlsplit(candidate.url)
            if url.netloc != portal.netloc:
                continue
            path = url.path.rstrip("/")
            if path == "/student/index" and not clicked_exam:
                if step != "exam":
                    step = "exam"
                    print("已进入学习园地，等待「进入考试」。")
                    if on_status is not None:
                        on_status(step)
                entry = candidate.get_by_text("进入考试", exact=True)
                if click_unique_visible(entry, candidate):
                    clicked_exam = True
                    if on_status is not None:
                        on_status("waiting_exam")
                break
            if path == portal.path.rstrip("/") and not clicked_learning and step != "exam":
                if step != "learning":
                    step = "learning"
                    print("正在打开在线学习的「学习园地」。")
                    if on_status is not None:
                        on_status(step)
                garden = candidate.get_by_text("学习园地", exact=True)
                online = candidate.get_by_role("link", name="在线学习", exact=True).or_(
                    candidate.get_by_role("button", name="在线学习", exact=True)
                )
                if click_unique_visible(garden, candidate) or click_unique_visible(online, candidate):
                    clicked_learning = True
                break

        try:
            page.wait_for_timeout(poll_ms)
        except Exception:
            if not page.is_closed():
                raise
    return page, []


def wait_for_questions(ctx, page, timeout_s, exam_url, poll_ms=1000, stop_event=None):
    """等待题目；登录落到门户或新标签页时自动回到指定考试页。"""
    start = time.time()
    last_tip = 0
    auth_seen = False
    redirected_after_login = False
    target = urlsplit(exam_url)
    while time.time() - start < timeout_s:
        if stop_event is not None and stop_event.is_set():
            return page, []
        page, qs = extract_questions_from_pages(ctx, page)
        if qs:
            return page, qs

        live_pages = []
        for candidate in ctx.pages:
            try:
                if not candidate.is_closed():
                    live_pages.append(candidate)
            except Exception:
                pass
        urls = []
        for candidate in live_pages:
            try:
                urls.append((candidate, candidate.url or ""))
            except Exception:
                pass
        if any("authserver/login" in url for _, url in urls):
            auth_seen = True

        # 统一认证通常先返回“智慧体育门户”，这里自动继续进入指定考试。
        target_site_pages = []
        for candidate, url in urls:
            try:
                parsed = urlsplit(url)
                if (
                    parsed.netloc == target.netloc
                    and parsed.path != target.path
                    and "authserver/login" not in url
                ):
                    target_site_pages.append((candidate, url))
            except Exception:
                pass

        if not redirected_after_login and (auth_seen or target_site_pages):
            post_login = [
                (candidate, url) for candidate, url in urls
                if url.startswith("http") and "authserver/login" not in url
            ]
            if post_login:
                page = (target_site_pages or post_login)[-1][0]
                try:
                    print("\n检测到登录已完成，正在从门户自动进入考试页面……", flush=True)
                    page.goto(exam_url, wait_until="domcontentloaded", timeout=30000)
                    redirected_after_login = True
                    continue
                except Exception as e:
                    print(f"自动进入考试页面失败：{e}")

        now = time.time() - start
        if now - last_tip >= 15:
            last_tip = now
            try:
                u = page.url
            except Exception:
                u = "?"
            n_inp = len(qs)
            print(f"  ...等待中({int(now)}s) 当前页面控件组={n_inp} URL={u[:80]}")
        page.wait_for_timeout(poll_ms)
    return page, []


class ExamRunError(RuntimeError):
    """桌面应用可直接显示的运行错误。"""


def hold_open(stop_event=None, ctx=None):
    """保留浏览器，直到用户结束会话或关闭浏览器。"""
    try:
        while stop_event is None or not stop_event.is_set():
            if ctx is None:
                time.sleep(1)
                continue
            pages = ctx.pages
            if not pages:
                return
            try:
                pages[0].wait_for_timeout(300)
            except Exception:
                if not pages[0].is_closed():
                    raise
    except KeyboardInterrupt:
        pass


def open_browser(args, p):
    """返回 (cdp_mode, browser, ctx, page)。"""
    if args.cdp is not None:
        print(f"连接已启动的 Chrome(调试端口 {args.cdp}) ...")
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{args.cdp}")
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        page = None
        for pg in ctx.pages:
            if "exam" in (pg.url or ""):
                page = pg
                break
        if page is None:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
        return True, browser, ctx, page

    ch = args.channel
    bundled = getattr(args, "bundled_browsers", None)
    browser_args = [
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=ChromeWhatsNewUI",
    ]

    if not args.reuse_login:
        print(f"启动全新登录浏览器(channel={ch or 'chromium'})，本次退出后不保留账号登录态。")
        kwargs = dict(headless=False, slow_mo=args.slow_mo, args=browser_args)
        if bundled is not None:
            executable = Path(p.chromium.executable_path).resolve()
            if not executable.is_relative_to(bundled.resolve()) or not executable.is_file():
                raise ExamRunError("内置 Chromium 缺失，请重新安装或下载体育强鲸。")
            kwargs["executable_path"] = str(executable)
        elif ch:
            kwargs["channel"] = ch
        try:
            browser = p.chromium.launch(**kwargs)
        except Exception:
            if not ch and bundled is None:
                print("内置 Chromium 不可用,改用系统 Chrome 重试 ...")
                kwargs["channel"] = "chrome"
                browser = p.chromium.launch(**kwargs)
            else:
                raise
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        return False, browser, ctx, ctx.new_page()

    print(f"启动复用登录浏览器(channel={ch or 'chromium'}, 配置目录: {args.profile})。")
    kwargs = dict(
        headless=False,
        slow_mo=args.slow_mo,
        viewport={"width": 1280, "height": 900},
        args=browser_args,
    )
    if ch:
        kwargs["channel"] = ch
    try:
        ctx = p.chromium.launch_persistent_context(args.profile, **kwargs)
    except Exception as e:
        if not ch:
            print("内置 Chromium 不可用,改用系统 Chrome 重试 ...")
            kwargs["channel"] = "chrome"
            ctx = p.chromium.launch_persistent_context(args.profile, **kwargs)
        else:
            raise e
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    return False, None, ctx, page


def run_web(args, bank, *, on_status=None):
    stop_event = getattr(args, "stop_event", None)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        if on_status is not None:
            raise ExamRunError("浏览器组件缺失。请重新安装体育强鲸。") from None
        print("[错误] 缺少 playwright,请执行:")
        print("   pip install playwright")
        print("   python -m playwright install chromium")
        sys.exit(1)

    with sync_playwright() as p:
        try:
            cdp_mode, browser, ctx, page = open_browser(args, p)
        except ExamRunError:
            raise
        except Exception as e:
            if on_status is not None:
                if getattr(args, "bundled_browsers", None) is not None:
                    raise ExamRunError("内置 Chromium 启动失败，请重新安装或下载体育强鲸。") from e
                raise ExamRunError("浏览器启动失败。请重新打开体育强鲸后再试。") from e
            print("[错误] 启动/连接浏览器失败:", e)
            if args.cdp is not None:
                print("CDP 模式:Chrome 需以 --remote-debugging-port 启动,且需独立 user-data-dir。")
                print("建议改用默认(持久化)模式,或见 README。")
            return

        if stop_event is not None and stop_event.is_set():
            return

        portal_mode = urlsplit(args.url).path.rstrip("/") == "/home"
        # 已打开试卷的 CDP 会话继续使用现有页面。
        try:
            cur = page.url or ""
        except Exception:
            cur = ""
        if "exam" not in cur:
            try:
                page.goto(args.url, wait_until="domcontentloaded", timeout=30000)
            except Exception as e:
                if on_status is not None:
                    if page.is_closed():
                        return
                    raise ExamRunError("无法打开智慧体育，请连接校园网后重试。") from e
                print("打开页面出错(内网/网络?),可手动在窗口里操作:", e)

        if stop_event is not None and stop_event.is_set():
            return
        try:
            on_login_page = "authserver/login" in (page.url or "")
        except Exception:
            on_login_page = False
        if on_login_page and not args.reuse_login:
            if on_status is not None:
                on_status("login")
            fill_login_form(
                page,
                args.login_username,
                args.login_password,
                getattr(args, "captcha_provider", None),
            )
        # 不再继续持有密码；脚本从不写入文件或日志。
        args.login_password = None

        print("\n>>> 现在开始等待做题页面:检测到题目就自动开始,你不需要在终端按任何键。")
        print(">>> 如尚未登录成功，请在浏览器窗口中修正并完成登录。")

        try:
            if portal_mode:
                page, questions = wait_from_portal(
                    ctx, page, args.wait, args.url, stop_event, on_status
                )
            else:
                page, questions = wait_for_questions(
                    ctx, page, args.wait, args.url, stop_event=stop_event
                )
        except Exception:
            if on_status is not None and not ctx.pages:
                return
            raise

        # ---------------- dump 模式(无论是否识别到选项都保存整页 HTML) ----------------
        if args.dump:
            with open("page_dump.json", "w", encoding="utf-8") as f:
                json.dump(questions, f, ensure_ascii=False, indent=2)
            html = page.content()
            with open("page_dump.html", "w", encoding="utf-8") as f:
                f.write(html)
            print(f"\n检测到 {len(questions)} 组(题),已保存 page_dump.json / page_dump.html")
            for q in questions[:10]:
                print("-" * 50)
                print("题干:", (q["stem"][:120] or "(空)"))
                for o in q["options"][:6]:
                    print(f"   [{o['idx']}] {o['text'][:60]}")
            if not questions:
                print("(未识别到 radio/checkbox:可能还没登录、没进题目页,或页面不是标准结构)")
            print("\n已保存,退出(浏览器将关闭)。")
            if not cdp_mode:
                try:
                    ctx.close()
                except Exception:
                    pass
            return

        if not questions:
            if stop_event is not None and stop_event.is_set():
                print("\n操作已停止。")
                return
            if on_status is not None and not ctx.pages:
                return
            if on_status is not None:
                raise ExamRunError("等待考试页面超时。请确认登录成功后重试。")
            print(f"\n[超时] {args.wait} 秒内没检测到题目控件。")
            print("可能:未登录 / 未进入做题页 / 页面不是 radio-checkbox 结构。")
            print("建议先跑:  --dump  查看结构。")
            if not cdp_mode:
                hold_open(stop_event)
            return

        if on_status is not None:
            on_status("filling")

        # ---------------- 正式填答 ----------------
        limit = args.max if args.max else len(questions)
        total = min(limit, len(questions))
        answered = 0
        changed = 0
        already_correct = 0
        failed_clicks = 0
        matched = 0
        fuzzy_matched = 0
        unmatched = []

        for number, q in enumerate(questions[:limit], 1):
            if stop_event is not None and stop_event.is_set():
                print("\n操作已停止。")
                break
            entry, match_method, match_score = bank.find_detail(q["stem"])
            if entry is None:
                unmatched.append(
                    f"[{match_method} {match_score:.3f}] " + (q["stem"][:60] or "(空题干)")
                )
                continue
            matched += 1
            if match_method == "fuzzy":
                fuzzy_matched += 1
            targets = choose_targets(entry, q["options"])
            if not targets:
                unmatched.append("[有题未定答案] " + (q["stem"][:50] or "(空题干)"))
                continue

            if args.dry_run:
                labels = []
                for i in targets:
                    option = q["options"][i]
                    labels.append(str(option.get("value") or option.get("text", "")[:12]))
                print(
                    f"[预演 {number}/{total}] {match_method} {match_score:.3f} -> "
                    f"{','.join(labels)} | {q['stem'][:45]}"
                )
                answered += 1
                continue

            result = apply_targets(page, q, targets, args.delay)
            changed += result["changed"]
            already_correct += result["unchanged"]
            failed_clicks += result["failed"]
            if result["ok"]:
                answered += 1
            else:
                unmatched.append("[页面点击失败] " + (q["stem"][:50] or "(空题干)"))

        action = "预演可填" if args.dry_run else "已完成"
        print(f"\n处理 {total} 道,命中题库 {matched} 道,{action} {answered} 道。")
        if fuzzy_matched:
            print(f"其中 {fuzzy_matched} 道使用模糊匹配，请重点核对。")
        if not args.dry_run:
            print(
                f"页面状态变更 {changed} 项，原本已正确 {already_correct} 项，"
                f"失败 {failed_clicks} 项。"
            )
        if unmatched:
            print("\n未命中/未确定答案的题目,请人工检查:")
            for u in unmatched[:40]:
                print("   -", u)
            if len(unmatched) > 40:
                print(f"   ... 另有 {len(unmatched) - 40} 条")

        if stop_event is not None and stop_event.is_set():
            return
        if args.dry_run:
            print("\n预演完成，未点击任何选项。")
            if not cdp_mode:
                try:
                    ctx.close()
                except Exception:
                    pass
        elif cdp_mode:
            print("\n已填好。脚本退出,不会关闭你的浏览器——去点提交即可。")
        elif on_status is not None:
            on_status("review", answered, total)
            hold_open(stop_event, ctx)
        else:
            print("\n已填好。请在浏览器里核对并点提交。")
            print("提交完成后按 Ctrl+C 结束本脚本(浏览器会一直开着直到你按)。")
            hold_open(stop_event)


def main():
    ap = argparse.ArgumentParser(description="体育强鲸")
    ap.add_argument("bank", nargs="?", default=None,
                    help="题库 xlsx 文件路径(省略时自动从 Downloads 查找)")
    ap.add_argument("--url", default=PORTAL_URL, help="智慧体育门户或自定义考试地址")
    ap.add_argument("--inspect", action="store_true", help="只检查题库解析,不开浏览器")
    ap.add_argument("--dump", action="store_true", help="抓取页面结构,不选答案")
    ap.add_argument("--check-dump", nargs="?", const="page_dump.json", default=None,
                    metavar="JSON", help="离线校验页面抓取结果(默认 page_dump.json)")
    ap.add_argument("--dry-run", action="store_true", help="匹配并显示拟选答案,但不点击")
    ap.add_argument("--slow-mo", type=int, default=300, help="操作放慢毫秒数")
    ap.add_argument("--delay", type=int, default=150, help="每次点击后等待毫秒数")
    ap.add_argument("--max", type=int, default=0, help="最多处理多少道题(0=全部)")
    ap.add_argument("--wait", type=int, default=900, help="等待题目出现的最长秒数")
    ap.add_argument("--reuse-login", action="store_true",
                    help="不询问账号密码，复用 browser_profile 中已有的登录状态")
    ap.add_argument("--profile", default="./browser_profile",
                    help="--reuse-login 使用的持久化浏览器配置目录")
    ap.add_argument("--channel", default=None, help="系统浏览器: chrome / msedge (不装 chromium 时用)")
    ap.add_argument("--cdp", type=int, nargs="?", const=9222, default=None,
                    help="连接已启动的 Chrome 调试端口(高级用法)")
    args = ap.parse_args()

    if args.bank is None:
        args.bank = discover_bank_path()
        if args.bank is None:
            sys.exit(2)

    print("=" * 64)
    print("体育强鲸已启动")
    print(f"题库：{Path(args.bank).resolve()}")
    if args.check_dump is not None:
        print("模式：离线校验（不会启动浏览器）")
    elif args.inspect:
        print("模式：检查题库（不会启动浏览器）")
    elif args.dump:
        print("模式：抓取页面（不会选择答案）")
    elif args.dry_run:
        print("模式：安全预演（不会点击答案）")
    else:
        print("模式：自动选择答案（不会提交试卷）")
    print("=" * 64, flush=True)

    if args.max < 0:
        ap.error("--max 不能小于 0")
    if args.wait <= 0:
        ap.error("--wait 必须大于 0")
    if args.delay < 0 or args.slow_mo < 0:
        ap.error("--delay 和 --slow-mo 不能小于 0")

    bank = load_bank(args.bank)

    if args.inspect:
        inspect_mode(bank)
        return

    if args.check_dump is not None:
        check_dump_mode(bank, args.check_dump)
        return

    if bank.count == 0:
        print("题库为空,终止。请先 --inspect。")
        sys.exit(1)

    args.login_username = None
    args.login_password = None
    if not args.reuse_login:
        args.login_username, args.login_password = prompt_login_credentials()

    run_web(args, bank)


if __name__ == "__main__":
    main()
