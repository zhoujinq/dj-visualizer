# -*- coding: utf-8 -*-
"""收藏与硬盘录音记录无法读取时，覆盖前必须保留原文。离线浏览器回归测试。

用法：python tests/browser_favs_backup_check.py
"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from browser_storage_lofi_check import CHROME, quick_page, start_server, wait_until

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (("  " + str(detail)) if detail and not ok else ""), flush=True)


def state(pg, key="dj.favs"):
    return pg.evaluate("""key => {
      const backups = {};
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (k && k.startsWith(key + ".unreadable.")) backups[k] = localStorage.getItem(k);
      }
      return {value: localStorage.getItem(key), backups};
    }""", key)


def load(pg, values=None):
    pg.evaluate("""values => {
      localStorage.clear();
      for (const [k, v] of Object.entries(values)) localStorage.setItem(k, v);
    }""", values or {})
    pg.reload(wait_until="load")
    pg.wait_for_selector("#list .it .fav", state="attached", timeout=10000)
    return pg.evaluate("document.querySelector('#list .it').dataset.bvid")


def click_fav(pg):
    return pg.evaluate("""() => {
      const el = document.querySelector('#list .it');
      const id = el.dataset.bvid;
      el.querySelector('.fav').click();
      return id;
    }""")


def same(a, b):
    return isinstance(a, list) and len(a) == len(b) and sorted(a) == sorted(b)


def parsed(s):
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        return None


def install_fault(pg, mode, key="dj.favs"):
    pg.evaluate("""({mode, key}) => {
      const get = Storage.prototype.getItem;
      const set = Storage.prototype.setItem;
      const prefix = key + ".unreadable.";
      const f = window.fault = {wroteBackup: false, backupReads: 0, primaryReads: 0, primaryWrites: 0};
      window.restoreStorage = () => {
        Storage.prototype.getItem = get;
        Storage.prototype.setItem = set;
      };
      window.journal = [];
      Storage.prototype.setItem = function(k, v) {
        if (this === localStorage && k === key) {
          f.primaryWrites++;
          window.journal.push({type: "primary", value: v, backups: (() => {
            const out = [];
            for (let i = 0; i < this.length; i++) {
              const b = this.key(i);
              if (b && b.startsWith(prefix)) out.push(get.call(this, b));
            }
            return out;
          })()});
        }
        if (this === localStorage && k.startsWith(prefix)) {
          f.wroteBackup = true;
          if (mode === "backup-throw") throw new DOMException("quota", "QuotaExceededError");
          if (mode === "backup-silent") return;
          if (mode === "backup-mismatch") return set.call(this, k, "incorrect backup");
          set.call(this, k, v);
          if (mode === "concurrent") set.call(this, key, "{changed by another writer");
          if (mode === "concurrent-delete") this.removeItem(key);
          return;
        }
        return set.call(this, k, v);
      };
      Storage.prototype.getItem = function(k) {
        if (this === localStorage) {
          if (k === key) {
            f.primaryReads++;
            if (mode === "initial-read-fail") throw new DOMException("blocked", "SecurityError");
            if (mode === "final-read-fail" && f.primaryReads > 1)
              throw new DOMException("blocked", "SecurityError");
          }
          if (k.startsWith(prefix) && f.wroteBackup && mode === "backup-read-fail")
            throw new DOMException("blocked", "SecurityError");
        }
        return get.call(this, k);
      };
    }""", {"mode": mode, "key": key})


def restore(pg):
    pg.evaluate("window.restoreStorage && window.restoreStorage()")


CORRUPT = [
    ("截断 JSON", '["track-a", "track-b"'),
    ("无效 JSON", '  {坏数据\r\n不完整 <b>原文</b>  '),
    ("JSON 对象", '{"a":1}'),
    ("JSON null", "null"),
    ("JSON 数字", "123"),
    ("JSON 字符串", '"some text"'),
    ("JSON 布尔值", "false"),
    ("仅空白", "   "),
]


def main():
    srv, url = start_server()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
            ctx, pg, errs = quick_page(browser, url)
            wait_until(pg, "document.querySelector('#list .it .fav')")

            for label, raw in CORRUPT:
                first = load(pg, {"dj.favs": raw})
                before = state(pg)
                install_fault(pg, "none")
                clicked = click_fav(pg)
                journal = pg.evaluate("window.journal")
                restore(pg)
                after = state(pg)
                good = (before == {"value": raw, "backups": {}}
                        and list(after["backups"].values()) == [raw]
                        and parsed(after["value"]) == [clicked]
                        and len(journal) == 1 and raw in journal[0]["backups"])
                check("无法读取的收藏（%s）：覆盖前原文备份" % label, good,
                      {"first": first, "before": before, "after": after, "journal": journal})

            print("--- 正常与部分可读数据 ---", flush=True)
            load(pg)
            check("没有损坏记录时不显示恢复入口",
                  pg.evaluate("!document.getElementById('storageRecovery') || document.getElementById('storageRecovery').hidden"))

            normal = [
                ("缺少键", None),
                ("空字符串", ""),
                ("空数组", "[]"),
                ("有效收藏", '["saved-track"]'),
                ("混合数组", '[1,null,true,{},[],"saved-track"]'),
            ]
            for label, raw in normal:
                first = load(pg, {} if raw is None else {"dj.favs": raw})
                kept = ["saved-track"] if label in ("有效收藏", "混合数组") else []
                memory = pg.evaluate("[...S.favs]")
                clicked = click_fav(pg)
                after = state(pg)
                check("正常保存（%s），不创建备份" % label,
                      memory == kept and same(parsed(after["value"]), kept + [clicked])
                      and after["backups"] == {}, {"memory": memory, "after": after, "first": first})

            first = load(pg)
            raw = json.dumps([1, None, first, "saved-track"])
            load(pg, {"dj.favs": raw})
            clicked = click_fav(pg)
            after = state(pg)
            check("混合数组保留有效收藏，并能取消其中一首",
                  clicked == first and parsed(after["value"]) == ["saved-track"] and not after["backups"], after)

            raw = '["lost",'
            old = {"dj.favs.unreadable.1": "older backup", "dj.favs.unreadable.3": "another backup"}
            load(pg, dict(old, **{"dj.favs": raw}))
            click_fav(pg)
            after = state(pg)
            check("新备份不覆盖已有备份",
                  all(after["backups"].get(k) == v for k, v in old.items())
                  and raw in after["backups"].values() and len(after["backups"]) == 3, after)

            failures = [
                ("backup-throw", "备份写入失败"),
                ("backup-silent", "备份未写入"),
                ("backup-mismatch", "备份回读不一致"),
                ("backup-read-fail", "备份回读失败"),
                ("initial-read-fail", "保存前读取失败"),
                ("final-read-fail", "备份后读取主键失败"),
                ("concurrent", "备份后主键被其他写入者更改"),
                ("concurrent-delete", "备份后主键被其他写入者删除"),
            ]
            for mode, label in failures:
                load(pg, {"dj.favs": raw})
                install_fault(pg, mode)
                try:
                    click_fav(pg)
                    writes = pg.evaluate("window.fault.primaryWrites")
                finally:
                    restore(pg)
                after = state(pg)
                expected = raw
                if mode == "concurrent":
                    expected = "{changed by another writer"
                elif mode == "concurrent-delete":
                    expected = None
                check(label + "：拒绝覆盖", after["value"] == expected and writes == 0,
                      {"after": after, "primaryWrites": writes})

                if mode == "backup-throw":
                    clicked = click_fav(pg)
                    retried = state(pg)
                    ok = raw in retried["backups"].values() and isinstance(parsed(retried["value"]), list)
                    check("备份失败解除后再次保存会先备份", ok, retried)

            # 页面加载后被另一个页面改坏的值，也要在真正写入前检查。
            load(pg, {"dj.favs": "[]"})
            pg.evaluate("raw => localStorage.setItem('dj.favs', raw)", raw)
            click_fav(pg)
            after = state(pg)
            check("加载后才损坏的收藏也会备份", list(after["backups"].values()) == [raw], after)

            raw_download = CORRUPT[1][1]
            load(pg, {"dj.favs": raw_download})

            def download(name):
                try:
                    panel = pg.locator("#storageRecovery")
                    panel.wait_for(state="visible", timeout=1500)
                    if pg.locator("#storageRecovery details").count():
                        pg.locator("#storageRecovery details").evaluate("el => el.open = true")
                    button = pg.locator("#storageRecovery button").first
                    with pg.expect_download(timeout=2000) as info:
                        button.click()
                    with open(info.value.path(), "rb") as f:
                        data = f.read()
                    check(name, data == raw_download.encode("utf-8"), data)
                except Exception as e:
                    check(name, False, str(e).splitlines()[0])

            download("覆盖前可下载无法读取的原文")
            click_fav(pg)
            download("备份后可下载原样保存的原文")
            pg.reload(wait_until="load")
            wait_until(pg, "document.querySelector('#list .it .fav')")
            download("刷新后仍可下载备份原文")
            pg.set_viewport_size({"width": 390, "height": 844})
            pg.evaluate("document.getElementById('lib').classList.add('open')")
            check("移动端恢复入口不造成横向溢出",
                  pg.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            qa = os.environ.get("DJ_QA_DIR")
            if qa:
                os.makedirs(qa, exist_ok=True)
                pg.set_viewport_size({"width": 1280, "height": 800})
                pg.wait_for_timeout(400)
                pg.screenshot(path=os.path.join(qa, "favs-recovery.png"))
            check("收藏测试无页面脚本错误", not errs, errs)
            ctx.close()

            key = "dj.cafe.diskOff"
            cafe_cases = [
                ("损坏", "{bad", "none"),
                ("备份失败", "null", "backup-mismatch"),
                ("并发更改", "{bad", "concurrent"),
                ("读取失败", "{bad", "initial-read-fail"),
                ("混合数组", '["cafe-pick-02",3,null]', "none"),
                ("缺少键", None, "none"),
                ("空字符串", "", "none"),
            ]
            for label, value, mode in cafe_cases:
                init = None if value is None else "localStorage.setItem(%s,%s);" % (json.dumps(key), json.dumps(value))
                ctx, pg, errs = quick_page(browser, url, init, local_disk=True)
                try:
                    wait_until(pg, """() => document.getElementById('cafeDialog') &&
                        !document.getElementById('cfBindSet').disabled && S.videos.some(v => v.cafe)""")
                    pg.evaluate("CafeDesk.openGroup('pick', 0); window.confirm = () => true;")
                    install_fault(pg, mode, key)
                    pg.evaluate("document.getElementById('cfBindSet').click()")
                    wait_until(pg, """() => {
                        const m = document.querySelector('#cafeDialog')?.textContent || '';
                        return m.includes('已隐藏这组的硬盘录音');
                    }""")
                    triggered = pg.evaluate("""() =>
                        (document.querySelector('#cafeDialog')?.textContent || '').includes('已隐藏这组的硬盘录音')""")
                    fault = pg.evaluate("window.fault")
                    writes = fault["primaryWrites"]
                    restore(pg)
                    after = state(pg, key)
                    if mode != "none":
                        expected = "{changed by another writer" if mode == "concurrent" else value
                        ok = after["value"] == expected and writes == 0
                        if mode == "initial-read-fail":
                            ok = ok and fault["primaryReads"] > 0
                        else:
                            ok = ok and fault["wroteBackup"]
                    elif label == "损坏":
                        pg.evaluate("document.getElementById('cafeDialog').close()")
                        ok = (after["value"] == '["cafe-pick-01"]'
                              and list(after["backups"].values()) == [value]
                              and pg.locator("#storageRecovery").is_visible())
                    else:
                        kept = ["cafe-pick-02"] if label == "混合数组" else []
                        ok = parsed(after["value"]) == kept + ["cafe-pick-01"] and not after["backups"]
                    check("硬盘录音记录（%s）" % label, triggered and ok and not errs,
                          {"after": after, "writes": writes, "errors": errs})
                finally:
                    ctx.close()
            browser.close()
    finally:
        srv.shutdown()

    passed = sum(results)
    print("\n%d/%d 通过" % (passed, len(results)))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
