"""Independent configuration console for AgentRelay.

This module intentionally does not import or string-patch the legacy
``config_web`` page. The new console renders a fixed shell and asks the server
for data, so a single malformed section cannot take down the whole page.
"""
from __future__ import annotations

import html
import json
from typing import Any, Iterable


NAV_ITEMS = (
    ("overview", "总览"),
    ("agents", "Agent 接入"),
    ("models", "模型与 API"),
    ("fusion", "Fusion"),
    ("commander", "审查官"),
    ("sessions", "会话协作"),
    ("voice", "风格与画像"),
    ("memory", "记忆与肖像"),
)

NAV_ICONS = {
    "overview": '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    "agents": '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
    "models": '<path d="M4 7h16M7 4v6M17 14v6M4 17h16"/><circle cx="7" cy="17" r="1.5"/><circle cx="17" cy="7" r="1.5"/>',
    "fusion": '<circle cx="6" cy="12" r="3"/><circle cx="18" cy="6" r="3"/><circle cx="18" cy="18" r="3"/><path d="m8.6 10.5 6.8-3M8.6 13.5l6.8 3"/>',
    "commander": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
    "sessions": '<path d="M21 15a4 4 0 0 1-4 4H8l-5 3V7a4 4 0 0 1 4-4h10a4 4 0 0 1 4 4z"/><path d="M8 9h8M8 13h5"/>',
    "voice": '<path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2M12 19v3"/>',
    "memory": '<path d="M12 2a7 7 0 0 0-7 7c0 2.6 1.4 4.9 3.5 6.1V18a2 2 0 0 0 2 2h3a2 2 0 0 0 2-2v-2.9A7 7 0 0 0 12 2z"/><path d="M9 22h6"/>',
}


def _json_for_script(value: Any) -> str:
    return (
        json.dumps(value, ensure_ascii=False)
        .replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _text(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _config_mode_view(config: dict[str, Any]) -> dict[str, str]:
    """Describe where this page started without claiming runtime usage."""
    saved = bool(config.get("config_saved"))
    mode = str(config.get("config_mode") or ("existing" if saved else "first_run"))
    if mode not in {"existing", "first_run"}:
        mode = "existing" if saved else "first_run"
    if mode == "existing":
        return {
            "badge": "现有配置",
            "tag": "green",
            "title": "现有配置 · 正在修改",
            "detail": "已读取本机配置；安装器只更新文件，不会重置审查官或 Fusion。",
        }
    return {
        "badge": "首次初始化",
        "tag": "amber",
        "title": "首次初始化",
        "detail": "这是第一次打开配置页；下面是新的默认值，保存后才会写入本机。",
    }


def _provider_rows(items: Iterable[dict[str, Any]], kind: str) -> str:
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        provider_id = str(item.get("id") or "")
        name = str(item.get("name") or provider_id)
        enabled = bool(item.get("enabled", True))
        detail = str(
            item.get("endpoint")
            or item.get("base_url")
            or item.get("url")
            or item.get("model")
            or ""
        )
        state = "启用" if enabled else "停用"
        rows.append(
            "<div class='provider-row' data-kind='{kind}' data-id='{id}'>"
            "<div class='provider-main'><strong>{name}</strong>"
            "<small><code>{detail}</code></small></div>"
            "<div class='provider-actions'>"
            "<span class='tag {tag}'>{state}</span>"
            "<button class='btn small' type='button' data-test-kind='{kind}' "
            "data-test-id='{id}'>测试</button>"
            "<button class='btn small' type='button' data-edit-kind='{kind}' "
            "data-edit-id='{id}'>编辑</button>"
            "</div></div>".format(
                kind=_text(kind),
                id=_text(provider_id),
                name=_text(name),
                detail=_text(detail),
                state=state,
                tag="green" if enabled else "neutral",
            )
        )
    if not rows:
        return "<div class='empty-state'>尚未配置。可以在下方添加，或先运行本机扫描。</div>"
    return "".join(rows)


def render(config: dict[str, Any]) -> str:
    """Render the standalone page with an embedded, escaped initial snapshot."""
    model_count = sum(
        len(config.get(section) or [])
        for section in ("api_providers", "local_providers", "web_providers")
        if isinstance(config.get(section), list)
    )
    online = [
        item for item in (config.get("message_agents") or [])
        if isinstance(item, dict) and item.get("live")
    ]
    fusion_state = config.get("fusion_state") or {}
    snapshot = {
        "config": config,
        "counts": {"providers": model_count, "online": len(online)},
    }
    api_rows = _provider_rows(config.get("api_providers") or [], "api")
    local_rows = _provider_rows(config.get("local_providers") or [], "local")
    web_rows = _provider_rows(config.get("web_providers") or [], "web")
    peer_rows = "".join(
        "<tr><td><div class='session-name'><span class='avatar'>{host}</span>"
        "<div><strong>{name}</strong><small>{workspace}</small></div></div></td>"
        "<td>{host}</td><td><span class='tag green'>{state}</span></td>"
        "<td>{age}s</td></tr>".format(
            host=_text(str(peer.get("host") or "").upper()[:2]),
            name=_text(peer.get("display_name") or peer.get("name") or peer.get("address")),
            workspace=_text(peer.get("workspace") or ""),
            state=_text(peer.get("state") or "unknown"),
            age=_text(round(float(peer.get("age_seconds") or 0))),
        )
        for peer in online
    )
    if not peer_rows:
        peer_rows = "<tr><td colspan='4'><div class='empty-state'>暂无近期心跳。会话启动后会自动出现。</div></td></tr>"
    fusion_ready = bool(fusion_state.get("delegable"))
    fusion_reason = str(fusion_state.get("reason") or "未检查")
    fusion_badge = "可委派" if fusion_ready else "待检查"
    fusion_tag = "green" if fusion_ready else "amber"
    mode = _config_mode_view(config)
    commander = config.get("commander") or {}
    fusion = config.get("fusion") or {}
    mode_summary = (
        "审查官：{commander} · 终端 {terminal} · 最多 {agents} 个子 Agent | "
        "Fusion：{fusion} · Provider {provider} · {tool_mode}"
    ).format(
        commander="开启" if commander.get("enabled") else "关闭",
        terminal=commander.get("terminal_path") or commander.get("terminal") or "codex",
        agents=_text(commander.get("max_agents") or 5),
        fusion="启用" if fusion.get("enabled", True) else "停用",
        provider=fusion.get("provider_id") or "自动选择",
        tool_mode="只读" if (fusion.get("tool_mode") or "readonly") == "readonly" else "可修改",
    )
    nav_html = "".join(
        '<button type="button" data-goto="{key}"><svg viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor">{icon}</svg><span>{label}</span></button>'.format(
            key=_text(key),
            icon=NAV_ICONS[key],
            label=_text(label),
        )
        for key, label in NAV_ITEMS
    )
    page = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AgentRelay 配置工作台</title>
<style>
:root{--ink:#20262e;--ink-2:#4a5562;--muted:#7b8590;--paper:#f4f1eb;--panel:#fffdf9;--panel-2:#f8f5ef;--line:#ddd7cc;--line-2:#c9c1b4;--nav:#1f252c;--nav-ink:#f8f3ec;--nav-muted:#9aa5b0;--accent:#c65f3c;--accent-2:#a94a2f;--mint:#1f8a70;--mint-soft:#e3f2ec;--amber:#9c6814;--amber-soft:#fbf0d8;--red:#b23e3e;--red-soft:#f9e4e1;--blue:#35658f;--blue-soft:#e3edf5;--shadow:0 16px 44px rgba(38,43,50,.09);--shadow-sm:0 6px 20px rgba(38,43,50,.06);--radius:18px;--sans:"Avenir Next","Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;--mono:"SFMono-Regular","Cascadia Code",Consolas,monospace}
*{box-sizing:border-box}
html{scroll-behavior:smooth;overflow-x:hidden}
body{margin:0;min-height:100vh;color:var(--ink);background:radial-gradient(circle at 88% 5%,rgba(198,95,60,.13),transparent 30%),radial-gradient(circle at 8% 92%,rgba(31,138,112,.1),transparent 27%),var(--paper);font:14px/1.6 var(--sans);-webkit-font-smoothing:antialiased}
button,input,select,textarea{font:inherit}
button{cursor:pointer}
.shell{display:grid;grid-template-columns:252px minmax(0,1fr);min-height:100vh}
.rail{position:sticky;top:0;height:100vh;display:flex;flex-direction:column;overflow:auto;padding:24px 18px 18px;color:var(--nav-ink);background:radial-gradient(circle at 25% 0,rgba(255,255,255,.08),transparent 27%),linear-gradient(180deg,var(--nav),#1a2026 76%)}
.brand{display:flex;align-items:center;gap:12px;padding:2px 8px 24px}.mark{display:grid;place-items:center;width:42px;height:42px;flex:none;border-radius:13px;color:#fff7ef;background:linear-gradient(145deg,#d0754d,#a4472d);box-shadow:inset 0 1px rgba(255,255,255,.22),0 10px 22px rgba(0,0,0,.18);font:700 13px/1 var(--mono)}.brand strong{display:block;font-size:16px}.brand small{display:block;margin-top:2px;color:var(--nav-muted);font:10px/1.4 var(--mono);letter-spacing:.08em;text-transform:uppercase}
.rail-label{padding:8px 10px;color:#6d7883;font:10px/1.4 var(--mono);letter-spacing:.12em;text-transform:uppercase}.nav{display:grid;gap:3px}.nav button{display:flex;align-items:center;gap:11px;width:100%;min-height:42px;padding:9px 11px;border:1px solid transparent;border-radius:10px;color:var(--nav-muted);background:transparent;text-align:left;transition:.18s}.nav button:hover{color:var(--nav-ink);background:rgba(255,255,255,.055)}.nav button.active{color:#fffaf4;background:linear-gradient(90deg,rgba(198,95,60,.26),rgba(198,95,60,.07));border-color:rgba(233,153,120,.18)}.nav svg{width:17px;height:17px;flex:none;stroke-width:1.7}.nav .badge{margin-left:auto;padding:1px 7px;border-radius:99px;background:rgba(141,226,197,.14);color:#8de2c5;font:10px/1.8 var(--mono)}.rail-spacer{flex:1}.rail-note{margin:18px 4px 0;padding:14px;border:1px solid rgba(255,255,255,.08);border-radius:12px;background:rgba(255,255,255,.035)}.rail-note strong{display:block;font-size:12px}.rail-note p{margin:5px 0 0;color:#8f9aa5;font-size:11px;line-height:1.65}.rail-foot{display:flex;align-items:center;gap:8px;margin:16px 4px 2px;padding-top:14px;border-top:1px solid rgba(255,255,255,.08);color:#7b8691;font:10px/1.5 var(--mono)}.live-dot{width:6px;height:6px;border-radius:50%;background:#7fe0be;box-shadow:0 0 0 3px rgba(127,224,190,.12)}
.main{min-width:0;padding:26px 34px 100px}.topbar{display:flex;align-items:center;justify-content:space-between;gap:18px;margin-bottom:26px}.crumbs{display:flex;align-items:center;gap:8px;color:var(--muted);font-size:12px}.crumbs strong{color:var(--ink)}.top-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.pill{display:inline-flex;align-items:center;gap:7px;min-height:32px;padding:5px 10px;border:1px solid var(--line);border-radius:99px;color:var(--ink-2);background:rgba(255,253,249,.7);font-size:11px;white-space:nowrap}.pill .dot{width:7px;height:7px;border-radius:50%;background:var(--mint)}.pill.warn .dot{background:var(--amber)}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:36px;padding:7px 13px;border:1px solid var(--line);border-radius:10px;color:var(--ink);background:rgba(255,253,249,.8);font-size:12px;font-weight:650;transition:.16s}.btn:hover{border-color:var(--line-2);transform:translateY(-1px);box-shadow:var(--shadow-sm)}.btn:active{transform:none}.btn svg{width:15px;height:15px;stroke-width:1.8}.btn.primary{border-color:#99422a;color:#fff9f4;background:linear-gradient(145deg,#ca6240,#a7452b);box-shadow:0 6px 16px rgba(167,69,43,.17)}.btn.primary:hover{border-color:#863921;background:linear-gradient(145deg,#d26b48,#b74d31)}.btn.small{min-height:30px;padding:4px 9px;font-size:11px}.btn.danger{border-color:#ebc7c2;color:var(--red);background:#fff8f6}.btn[disabled]{opacity:.5;cursor:not-allowed;transform:none;box-shadow:none}.icon-btn{display:grid;place-items:center;width:34px;height:34px;padding:0;border:1px solid var(--line);border-radius:10px;color:var(--muted);background:var(--panel)}.icon-btn:hover{color:var(--ink);border-color:var(--line-2)}.icon-btn svg{width:16px;height:16px;stroke-width:1.8}
.view{display:none;animation:rise .3s ease both}.view.active{display:block}@keyframes rise{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
.page-head{display:flex;align-items:flex-end;justify-content:space-between;gap:20px;margin-bottom:20px;padding-bottom:18px;border-bottom:1px solid var(--line)}.eyebrow{margin-bottom:5px;color:var(--accent);font:10px/1.4 var(--mono);letter-spacing:.12em;text-transform:uppercase}h1{margin:0;font-size:30px;line-height:1.15;letter-spacing:-.035em;font-weight:720}.sub{margin:8px 0 0;max-width:780px;color:var(--muted);font-size:13px}.actions{display:flex;gap:8px;flex-wrap:wrap}
.hero{position:relative;display:grid;grid-template-columns:minmax(0,1.25fr) minmax(280px,.75fr);gap:24px;margin-bottom:18px;padding:27px;overflow:hidden;border:1px solid #2f3943;border-radius:22px;color:#fff9f3;background:radial-gradient(circle at 88% 10%,rgba(198,95,60,.34),transparent 36%),radial-gradient(circle at 8% 96%,rgba(31,138,112,.21),transparent 34%),linear-gradient(145deg,#20262e,#181d23);box-shadow:0 22px 60px rgba(29,34,40,.17)}.hero h2{position:relative;z-index:1;margin:0;max-width:580px;font-size:28px;line-height:1.18;letter-spacing:-.03em}.hero p{position:relative;z-index:1;margin:11px 0 0;max-width:620px;color:#b8c0c8;font-size:13px;line-height:1.75}.hero-actions{position:relative;z-index:1;display:flex;gap:9px;flex-wrap:wrap;margin-top:19px}.hero .btn{border-color:rgba(255,255,255,.14);color:#f7f2eb;background:rgba(255,255,255,.055)}.hero .btn:hover{border-color:rgba(255,255,255,.24);background:rgba(255,255,255,.09)}.hero .btn.primary{border-color:#d67a55;color:#fff;background:linear-gradient(145deg,#cf6a44,#ad4b2e)}.hero-side{position:relative;z-index:1;display:grid;gap:9px;align-content:center}.hero-check{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:11px 13px;border:1px solid rgba(255,255,255,.09);border-radius:12px;background:rgba(255,255,255,.045)}.hero-check span{color:#9faab5;font-size:11px}.hero-check strong{display:block;margin-top:1px;color:#fffaf4;font-size:13px}.hero-check .status{font:10px/1.4 var(--mono);color:#8de2c5;text-transform:uppercase}.hero-check .status.warn{color:#f2c37b}
.grid{display:grid;gap:15px;min-width:0}.cols-2{grid-template-columns:repeat(2,minmax(0,1fr))}.cols-3{grid-template-columns:repeat(3,minmax(0,1fr))}.cols-4{grid-template-columns:repeat(4,minmax(0,1fr))}.grid>*{min-width:0}.card{min-width:0;padding:19px;border:1px solid var(--line);border-radius:var(--radius);background:rgba(255,253,249,.87);box-shadow:0 1px 0 rgba(255,255,255,.8),var(--shadow-sm)}.card.dark{color:#fff9f4;border-color:#303943;background:linear-gradient(145deg,#252c34,#1c2229);box-shadow:none}.card.dark .hint,.card.dark .muted{color:#9da8b3}.card-head{display:flex;align-items:flex-start;justify-content:space-between;gap:14px;margin-bottom:13px}.card-head h3{margin:0;font-size:15px}.card-head p{margin:3px 0 0;color:var(--muted);font-size:12px}
.stat{padding:17px}.stat-top{display:flex;align-items:center;justify-content:space-between;gap:10px;color:var(--muted);font-size:11px}.stat-value{margin:10px 0 4px;font:680 33px/1 var(--mono);letter-spacing:-.06em}.stat-foot{display:flex;align-items:center;gap:6px;color:var(--muted);font-size:11px}.tag{display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:99px;font:10px/1.8 var(--mono);white-space:nowrap}.tag.green{color:#176f5a;background:var(--mint-soft);border:1px solid #bedfd4}.tag.amber{color:#87560b;background:var(--amber-soft);border:1px solid #ead4a0}.tag.red{color:#8e2c2c;background:var(--red-soft);border:1px solid #edc3bd}.tag.blue{color:#2d587d;background:var(--blue-soft);border:1px solid #c8dbe9}.tag.neutral{color:#5f6872;background:#eeeae3;border:1px solid #ded8cd}
.list{display:grid;gap:8px}.row{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:12px 13px;border:1px solid var(--line);border-radius:12px;background:rgba(255,255,255,.48)}.row:hover{border-color:var(--line-2)}.row-main{display:flex;align-items:center;gap:11px;min-width:0;flex:1}.row-main>div{min-width:0}.row-icon{display:grid;place-items:center;width:37px;height:37px;flex:none;border:1px solid var(--line);border-radius:11px;color:var(--ink-2);background:var(--panel-2)}.row-icon svg{width:18px;height:18px}.row strong{display:block;overflow:hidden;font-size:13px;text-overflow:ellipsis;white-space:nowrap}.row small{display:block;margin-top:2px;overflow:hidden;color:var(--muted);font-size:11px;text-overflow:ellipsis;white-space:nowrap}.row-end{display:flex;align-items:center;gap:7px;flex:none}.hint{margin:5px 0 0;color:var(--muted);font-size:11.5px;line-height:1.65}.mono{font-family:var(--mono)}
.callout{display:flex;gap:11px;padding:13px 14px;border:1px solid #e9d0a2;border-radius:13px;background:linear-gradient(135deg,#fdf5e5,#fbf0d8);color:#6f4c11;font-size:12px;line-height:1.7}.callout.green{border-color:#bfe0d5;background:linear-gradient(135deg,#eef8f4,#e2f1eb);color:#1a5f4e}.callout.red{border-color:#ebc6c1;background:linear-gradient(135deg,#fdf0ed,#f9e4e1);color:#7d2d2d}.callout-icon{display:grid;place-items:center;width:26px;height:26px;flex:none;border-radius:8px;background:#f1d596;color:#79500a;font-weight:800}.callout.green .callout-icon{background:#c7e7db;color:#176f5a}.callout.red .callout-icon{background:#efcac4;color:#8e2c2c}
input,select,textarea{width:100%;min-height:40px;padding:9px 11px;border:1px solid var(--line);border-radius:9px;color:var(--ink);background:rgba(255,255,255,.72);outline:0;transition:.16s}textarea{min-height:86px;resize:vertical}input:focus,select:focus,textarea:focus{border-color:#b57960;background:#fff;box-shadow:0 0 0 3px rgba(198,95,60,.11)}.form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:15px}.field{display:grid;gap:6px}.field.full{grid-column:1/-1}.field label{color:var(--ink-2);font-size:11.5px;font-weight:650}.field small{color:var(--muted);font-size:10.5px}.field-wrap{position:relative}.field-wrap input{padding-right:42px}.field-wrap .icon-btn{position:absolute;right:4px;top:4px;width:32px;height:32px;border-color:transparent;background:transparent}
.switch-row{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:12px 13px;border:1px solid var(--line);border-radius:12px;background:rgba(255,255,255,.45)}.switch-row strong{display:block;font-size:12px}.switch-row small{display:block;margin-top:2px;color:var(--muted);font-size:11px;line-height:1.6}.switch{position:relative;width:42px;height:24px;flex:none}.switch input{position:absolute;opacity:0;width:0;height:0}.slider{position:absolute;inset:0;border-radius:99px;background:#c8c2b9;cursor:pointer;transition:.18s}.slider::before{content:"";position:absolute;left:3px;top:3px;width:18px;height:18px;border-radius:50%;background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.16);transition:.18s}.switch input:checked+.slider{background:var(--mint)}.switch input:checked+.slider::before{transform:translateX(18px)}
.provider-row{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:12px 13px;border:1px solid var(--line);border-radius:12px;background:rgba(255,255,255,.48)}.provider-main{min-width:0}.provider-main strong{display:block;font-size:13px}.provider-main small{display:block;margin-top:2px;overflow:hidden;color:var(--muted);font-size:11px;text-overflow:ellipsis;white-space:nowrap}.provider-actions{display:flex;align-items:center;gap:6px;flex:none}.empty-state{padding:22px;border:1px dashed var(--line-2);border-radius:12px;color:var(--muted);font-size:12px;text-align:center}
.table{width:100%;border-collapse:collapse;font-size:12px}.table th{padding:8px 9px;border-bottom:1px solid var(--line);color:var(--muted);font:10px/1.4 var(--mono);font-weight:500;text-align:left}.table td{padding:11px 9px;border-bottom:1px solid #eee9e1;vertical-align:middle}.table tr:last-child td{border-bottom:0}.session-name{display:flex;align-items:center;gap:9px}.avatar{display:grid;place-items:center;width:30px;height:30px;flex:none;border-radius:9px;color:#fff;background:#3d6d61;font:700 10px/1 var(--mono)}
.banner{display:none;align-items:flex-start;gap:11px;margin-bottom:16px;padding:12px 14px;border:1px solid #e9c4bd;border-radius:13px;background:#fff7f4;color:#7e3027}.banner.show{display:flex;animation:rise .24s ease both}.banner p{margin:2px 0 0;color:#925248;font-size:11.5px;line-height:1.6}.banner .icon-btn{margin-left:auto;flex:none}.banner-mark{display:grid;place-items:center;width:27px;height:27px;flex:none;border-radius:8px;background:#f3d5cf;color:#a23d33;font-weight:800}
.modebar{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;margin-bottom:16px;padding:13px 15px;border:1px solid var(--line);border-radius:14px;background:rgba(255,253,249,.82);box-shadow:var(--shadow-sm)}.modebar>div{min-width:0;flex:1}.modebar.existing{border-color:#bedfd4;background:linear-gradient(135deg,#f4fbf7,#e8f4ee)}.modebar.first-run{border-color:#ead4a0;background:linear-gradient(135deg,#fdf8ec,#fbf0d8)}.modebar strong{display:block;font-size:13px}.modebar p{margin:3px 0 0;color:var(--ink-2);font-size:11.5px;line-height:1.65}.modebar-summary{margin-top:7px;color:var(--muted);font:10.5px/1.7 var(--mono);overflow-wrap:anywhere;word-break:break-word}
.wizard{display:none;margin-bottom:18px;padding:18px 20px;border:1px solid #d7c3a3;border-radius:16px;background:linear-gradient(135deg,#fffaf0,#f8f2e6);box-shadow:var(--shadow-sm)}.wizard.show{display:block;animation:rise .24s ease both}.wizard-head{display:flex;align-items:flex-start;justify-content:space-between;gap:14px;margin-bottom:12px}.wizard-head h3{margin:0;font-size:16px}.wizard-head p{margin:4px 0 0;color:var(--ink-2);font-size:12px}.wizard-steps{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:14px}.wizard-pill{padding:5px 10px;border:1px solid var(--line);border-radius:99px;background:rgba(255,255,255,.7);color:var(--muted);font-size:11.5px}.wizard-pill.active{border-color:var(--accent);background:var(--accent);color:#fff;font-weight:650}.wizard-pill.done{border-color:#9cd1bf;background:var(--mint-soft);color:#176f5a}.wizard-foot{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.toast-stack{position:fixed;right:22px;bottom:22px;z-index:60;display:grid;gap:8px;max-width:min(380px,calc(100vw - 44px))}.toast{display:flex;align-items:flex-start;gap:9px;padding:11px 13px;border:1px solid #343e48;border-radius:12px;color:#f8f3ec;background:#242b33;box-shadow:0 16px 42px rgba(18,22,27,.24);font-size:12px;animation:toastIn .2s ease both}.toast .toast-mark{width:8px;height:8px;flex:none;margin-top:5px;border-radius:50%;background:#8de2c5}.toast.error .toast-mark{background:#f1978c}.toast.info .toast-mark{background:#f0c477}@keyframes toastIn{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}.closed-screen{display:grid;min-height:68vh;place-items:center;text-align:center}.closed-mark{display:grid;place-items:center;width:64px;height:64px;margin:0 auto 18px;border-radius:50%;color:#fff;background:var(--mint);font-size:30px;box-shadow:0 14px 36px rgba(31,138,112,.22)}.closed-screen h2{margin:0 0 8px}.closed-screen p{max-width:520px;margin:0 auto;color:var(--muted)}.closed-command{display:inline-block;margin:18px 0 0;padding:9px 13px;border:1px solid var(--line);border-radius:9px;color:var(--ink-2);background:var(--panel-2);font:12px/1.5 var(--mono)}
.modal-backdrop{position:fixed;inset:0;z-index:40;display:none;align-items:center;justify-content:center;padding:20px;background:rgba(24,29,35,.46);backdrop-filter:blur(5px)}.modal-backdrop.show{display:flex;animation:fade .18s ease both}@keyframes fade{from{opacity:0}to{opacity:1}}.modal{width:min(620px,100%);max-height:calc(100vh - 40px);overflow:auto;border:1px solid #d9d1c4;border-radius:20px;background:var(--panel);box-shadow:0 28px 90px rgba(22,27,33,.28);animation:modalIn .22s cubic-bezier(.2,.8,.2,1) both}@keyframes modalIn{from{opacity:0;transform:translateY(10px) scale(.99)}to{opacity:1;transform:none}}.modal-head{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;padding:20px 21px 15px;border-bottom:1px solid var(--line)}.modal-head h3{margin:0;font-size:17px}.modal-head p{margin:3px 0 0;color:var(--muted);font-size:11.5px}.modal-body{padding:19px 21px}.modal-foot{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:14px 21px 19px;border-top:1px solid var(--line)}
.result{display:none;margin-top:14px;border:1px solid var(--line);border-radius:12px;overflow:hidden}.result.show{display:block}.result-head{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:9px 12px;border-bottom:1px solid var(--line);background:var(--panel-2);font-size:11px}.result-body{padding:12px;font:11px/1.7 var(--mono);white-space:pre-wrap;overflow-wrap:anywhere}.result.ok .result-head{background:#eef8f4;color:#176f5a}.result.fail .result-head{background:#fdf0ed;color:#8e2c2c}
.test-summary{margin-top:14px;padding:11px 12px;border:1px solid var(--line);border-radius:10px;color:var(--muted);background:var(--panel-2);font:11px/1.7 var(--mono);overflow-wrap:anywhere}
.spinner{width:13px;height:13px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:spin .7s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}
.dirtybar{position:fixed;left:calc(252px + 34px);right:34px;bottom:20px;z-index:30;display:none;align-items:center;justify-content:space-between;gap:16px;padding:11px 12px 11px 16px;border:1px solid #333c46;border-radius:14px;color:#f8f3ec;background:rgba(32,38,46,.94);backdrop-filter:blur(12px);box-shadow:0 18px 54px rgba(22,27,33,.22)}.dirtybar.show{display:flex}.dirtybar span{display:flex;align-items:center;gap:8px;font-size:11.5px}.dirty-dot{width:7px;height:7px;border-radius:50%;background:#f0c477}
.close-overlay{position:fixed;inset:0;z-index:80;display:none;place-items:center;padding:24px;background:rgba(31,37,44,.92);color:#fff9f3;backdrop-filter:blur(9px)}.close-overlay.show{display:grid}.close-card{width:min(520px,100%);padding:27px;border:1px solid rgba(255,255,255,.1);border-radius:20px;background:linear-gradient(145deg,#252c34,#1b2127);box-shadow:0 28px 90px rgba(0,0,0,.28)}.close-card h2{margin:0;font-size:22px}.close-card p{margin:7px 0 0;color:#aab5c0;font-size:12px;line-height:1.7}.close-steps{display:grid;gap:8px;margin-top:18px}.close-step{display:flex;align-items:center;gap:10px;padding:10px 11px;border:1px solid rgba(255,255,255,.08);border-radius:10px;color:#8f9ba7;font-size:12px}.close-step .step-mark{display:grid;place-items:center;width:18px;height:18px;border:1px solid rgba(255,255,255,.18);border-radius:50%;font:10px/1 var(--mono)}.close-step.done{color:#e8f5ef;border-color:rgba(141,226,197,.18);background:rgba(141,226,197,.06)}.close-step.done .step-mark{border-color:#8de2c5;color:#8de2c5}.close-step.active{color:#fff9f3;border-color:rgba(240,196,119,.22);background:rgba(240,196,119,.06)}.close-step.active .step-mark{border-color:#f0c477;color:#f0c477}
.closed-screen{display:grid;min-height:65vh;place-items:center;text-align:center}.closed-mark{display:grid;place-items:center;width:62px;height:62px;margin:0 auto 16px;border-radius:19px;background:var(--mint-soft);color:var(--mint);font-size:25px}.closed-screen h2{margin:0;font-size:25px}.closed-screen p{max-width:440px;margin:9px auto 19px;color:var(--muted);font-size:12.5px;line-height:1.7}
@media(max-width:1080px){.shell{grid-template-columns:220px minmax(0,1fr)}.main{padding:24px 24px 100px}.hero{grid-template-columns:1fr}.cols-4{grid-template-columns:repeat(2,minmax(0,1fr))}.dirtybar{left:calc(220px + 24px);right:24px}}
@media(max-width:860px){.shell{display:block}.rail{position:relative;width:100%;max-width:100vw;height:auto;padding:15px;overflow:hidden}.brand{padding-bottom:14px}.nav{display:flex;flex-wrap:wrap;max-width:100%;padding-bottom:4px}.nav button{width:auto;flex:none;white-space:nowrap}.nav .badge{display:none}.rail-label,.rail-note,.rail-spacer{display:none}.main{padding:19px 15px 110px}.topbar,.page-head{align-items:flex-start;flex-direction:column;gap:12px}.top-actions{width:100%;max-width:100%;overflow-x:auto;scrollbar-width:none}.top-actions::-webkit-scrollbar{display:none}.cols-2,.cols-3,.cols-4,.form{grid-template-columns:1fr}.field.full{grid-column:auto}.hero{padding:21px}.hero h2{font-size:24px}.row,.provider-row{align-items:stretch;flex-direction:column}.row-main,.provider-main{width:100%}.row-end,.provider-actions{width:100%;justify-content:flex-start}.dirtybar{left:15px;right:15px;bottom:14px}.modal-foot{align-items:stretch;flex-direction:column}.modal-foot .actions{width:100%}.modal-foot .btn{flex:1}.table-wrap{max-width:100%;overflow:auto}.table{min-width:640px}.modebar{flex-direction:column;gap:9px}.modebar .tag{align-self:flex-start}}
/* Layout polish: consistent rhythm, safe long-text wrapping and clearer blocks. */
.main{min-width:0;padding:34px 40px 112px}
.topbar{gap:20px;margin-bottom:30px}
.page-head{gap:22px;margin-bottom:24px;padding-bottom:20px}
.sub{margin-top:10px;line-height:1.75}
.hero{padding:30px}
.hero h2{line-height:1.2}
.hero p{margin-top:12px;line-height:1.8}
.hero-actions{margin-top:21px}
.grid{gap:16px}
.card{padding:21px}
.card-head{margin-bottom:15px}
.card-head p{margin-top:4px;line-height:1.6}
.list{gap:9px}
.row,.provider-row{padding:13px 14px}
.hint{margin-top:6px;line-height:1.7}
.preview-box{min-width:0;max-width:100%;overflow-wrap:anywhere;word-break:break-word;line-height:1.8}
.modebar{padding:15px 16px;margin-bottom:18px;gap:18px}
.modebar p{margin-top:4px;line-height:1.75}
.modebar-summary{margin-top:9px;line-height:1.8}
.closed-screen{padding-top:40px;padding-bottom:40px}
.closed-screen p{margin-top:12px;line-height:1.8}
.closed-command{max-width:100%;overflow-wrap:anywhere}
.custom-select{position:relative;width:100%;min-width:0}
.custom-select>select{position:absolute;width:1px;height:1px;margin:0;padding:0;opacity:0;pointer-events:none}
.select-trigger{display:flex;align-items:center;justify-content:space-between;gap:10px;width:100%;min-height:40px;padding:9px 11px;border:1px solid var(--line);border-radius:9px;color:var(--ink);background:rgba(255,255,255,.72);text-align:left;transition:border-color .16s,box-shadow .16s,background .16s}
.select-trigger:hover{border-color:var(--line-2);background:#fff}
.select-trigger:focus-visible{outline:0;border-color:#b57960;background:#fff;box-shadow:0 0 0 3px rgba(198,95,60,.11)}
.custom-select.open .select-trigger{border-color:#b57960;background:#fff;box-shadow:0 0 0 3px rgba(198,95,60,.11)}
.select-value{display:block;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px}
.select-caret{flex:none;width:14px;height:14px;color:var(--muted);transition:transform .18s}
.custom-select.open .select-caret{transform:rotate(180deg)}
.select-menu{position:absolute;left:0;right:0;top:calc(100% + 6px);z-index:70;display:none;max-height:240px;overflow:auto;padding:5px;border:1px solid var(--line);border-radius:12px;background:var(--panel);box-shadow:0 18px 44px rgba(30,35,42,.16)}
.custom-select.open .select-menu{display:block;animation:selectIn .16s ease both}
@keyframes selectIn{from{opacity:0;transform:translateY(-4px)}to{opacity:1;transform:none}}
.select-option{display:flex;align-items:center;justify-content:space-between;gap:10px;width:100%;padding:9px 10px;border:0;border-radius:8px;color:var(--ink-2);background:transparent;text-align:left;font-size:12.5px}
.select-option:hover,.select-option.focused{background:var(--panel-2);color:var(--ink)}
.select-option[aria-selected="true"]{color:#176f5a;background:var(--mint-soft);font-weight:650}
.select-option .check{flex:none;width:13px;height:13px;opacity:0}
.select-option[aria-selected="true"] .check{opacity:1}
.select-option-label{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
@media(max-width:1080px){.main{padding:26px 26px 104px}}
@media(max-width:860px){.main{padding:20px 16px 112px}.topbar{margin-bottom:20px}.page-head{margin-bottom:18px;padding-bottom:16px}.card{padding:18px}.hero{padding:22px}.modebar{padding:14px}.closed-screen{padding-top:28px;padding-bottom:28px}}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation-duration:.01ms!important;animation-iteration-count:1!important;transition-duration:.01ms!important;scroll-behavior:auto!important}}
</style>
</head>
<body>
<div class="shell">
<aside class="rail" aria-label="主导航">
<div class="brand"><span class="mark" aria-hidden="true">AR</span><div><strong>AgentRelay Studio</strong><small>Local workspace</small></div></div>
<div class="rail-label">工作台</div>
<nav class="nav" id="nav">__NAV__</nav>
<div class="rail-label" style="margin-top:16px">状态</div>
<div class="rail-note"><strong>配置不是结论</strong><p>开关代表允许调用，不等于已经工作。页面会同时展示最近调用与失败证据。</p></div>
<div class="rail-spacer"></div>
<div class="rail-foot"><span class="live-dot"></span><span>127.0.0.1 · 本地会话</span></div>
</aside>
<main class="main">
<div class="topbar">
<div class="crumbs"><span>本机配置中心</span><span>/</span><strong id="crumb">总览</strong></div>
<div class="top-actions"><span class="pill"><span class="dot"></span><strong id="online-pill">__ONLINE__</strong> 会话在线</span><span class="pill warn"><span class="dot"></span><span id="fusion-pill">Fusion __FUSION_BADGE__</span></span><button class="icon-btn" type="button" id="close-button" title="完成并关闭" aria-label="完成并关闭"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M20 6 9 17l-5-5"/></svg></button></div>
</div>
<div class="banner" id="error-banner" role="alert"><span class="banner-mark">!</span><div><strong id="error-title">操作失败</strong><p id="error-text"></p></div><button class="icon-btn" type="button" onclick="hideError()" aria-label="关闭错误提示"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
<div class="modebar __MODE_CLASS__" id="mode-bar"><div><strong id="mode-title">__MODE_TITLE__</strong><p id="mode-detail">__MODE_DETAIL__</p><div class="modebar-summary" id="mode-summary">__MODE_SUMMARY__</div></div><span class="tag __MODE_TAG__" id="mode-badge">__MODE_BADGE__</span></div>
<section class="wizard" id="wizard-bar" aria-label="初始化分步引导"><div class="wizard-head"><div><h3 id="wizard-title">初始化引导 · 第 1 / 5 步</h3><p id="wizard-desc">按步骤逐项完成基础配置；每一步都可直接跳过，也可以随时跳出进入自由编辑。</p></div><button class="btn small" type="button" id="wizard-exit-button">跳出引导，自由编辑</button></div><div class="wizard-steps" id="wizard-steps"></div><div class="wizard-foot"><span class="hint" id="wizard-tip" style="margin:0">在下方当前面板中直接编辑或跳过即可。</span><div class="actions"><button class="btn small" type="button" id="wizard-prev-button">上一步</button><button class="btn small" type="button" id="wizard-skip-button">跳过此步</button><button class="btn small primary" type="button" id="wizard-next-button">下一步</button></div></div></section>
<section id="view-overview" class="view active">
<div class="page-head"><div><div class="eyebrow">Workspace overview</div><h1>配置状态与实际使用</h1><p class="sub">把“已安装”“可调用”“最近真实调用”分开显示。跨会话与 Fusion 都会明确区分在线、待检查与失败。</p></div><div class="actions"><button class="btn" type="button" id="start-wizard-button">分步引导</button><button class="btn" type="button" id="diagnose-button"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="m12 3 9 5-9 5-9-5z"/><path d="m3 12 9 5 9-5M3 16l9 5 9-5"/></svg>运行体检</button><button class="btn primary" type="button" data-goto="models">配置模型</button></div></div>
<section class="hero"><div><div class="eyebrow" style="color:#e4a083">Current state</div><h2>先看清链路，再决定要不要调整。</h2><p>会话列表默认展示近期在线会话并自动刷新。Fusion 与审查官分别显示配置状态与最近调用；没有证据时不会伪装成“已工作”。</p><div class="hero-actions"><button class="btn primary" type="button" data-goto="fusion">查看 Fusion</button><button class="btn" type="button" id="refresh-all-button">刷新全部状态</button></div></div><div class="hero-side"><div class="hero-check"><div><span>跨会话总线</span><strong id="hero-online">__ONLINE__ 个近期会话</strong></div><div class="status">live</div></div><div class="hero-check"><div><span>Fusion</span><strong id="hero-fusion">__FUSION_REASON__</strong></div><div class="status warn">__FUSION_BADGE__</div></div><div class="hero-check"><div><span>审查官</span><strong id="hero-commander">依据配置与最近调用</strong></div><div class="status warn">可检查</div></div></div></section>
<div class="grid cols-4" style="margin-bottom:15px"><article class="card stat"><div class="stat-top"><span>在线会话</span><span class="tag green">LIVE</span></div><div class="stat-value" id="stat-online">__ONLINE__</div><div class="stat-foot"><span>自动刷新</span><span>近期心跳</span></div></article><article class="card stat"><div class="stat-top"><span>可用模型</span><span class="tag blue">API</span></div><div class="stat-value" id="stat-providers">__PROVIDERS__</div><div class="stat-foot"><span>API / 本地 / 网页</span></div></article><article class="card stat"><div class="stat-top"><span>Fusion</span><span class="tag __FUSION_TAG__">__FUSION_BADGE__</span></div><div class="stat-value" style="font-size:22px" id="stat-fusion">__FUSION_BADGE__</div><div class="stat-foot"><span id="stat-fusion-reason">__FUSION_REASON__</span></div></article><article class="card stat"><div class="stat-top"><span>审查官</span><span class="tag __COMMANDER_TAG__">__COMMANDER_BADGE__</span></div><div class="stat-value" style="font-size:22px" id="stat-commander">__COMMANDER_BADGE__</div><div class="stat-foot"><span id="stat-commander-reason">__COMMANDER_REASON__</span></div></article></div>
<div class="grid cols-2"><article class="card"><div class="card-head"><div><h3>Agent 在线情况</h3><p>默认展示近期心跳，不再藏在范围下拉框里</p></div><button class="btn small" type="button" data-goto="sessions">查看全部</button></div><div id="overview-peers"><div class="empty-state">正在读取会话…</div></div></article><article class="card"><div class="card-head"><div><h3>模型可用情况</h3><p>测试使用当前表单参数，失败会保留详情</p></div><button class="btn small" type="button" data-goto="models">管理模型</button></div><div id="overview-models"><div class="empty-state">正在读取模型…</div></div></article></div>
</section>
<section id="view-agents" class="view"><div class="page-head"><div><div class="eyebrow">Agent connections</div><h1>Agent 接入</h1><p class="sub">直接在这里写入或移除 Hook 与 Skill。移除只清理 AgentRelay 自己的内容，先备份，不动你已有的其他 Hook 和配置。</p></div><div class="actions"><button class="btn" type="button" id="apply-targets-button">刷新接入状态</button></div></div><div id="agent-list" class="list"></div><div class="callout" style="margin-top:16px"><span class="callout-icon">!</span><div><strong>移除会立即生效。</strong>请先关闭对应 Agent 再操作；修改完成后需要重启该 Agent 才能加载新 Hook。</div></div></section>
<section id="view-models" class="view"><div class="page-head"><div><div class="eyebrow">Models & providers</div><h1>模型与 API</h1><p class="sub">测试直接使用当前表单参数，不需要先保存；密钥不回显，失败会保留 HTTP 状态与提示。</p></div><div class="actions"><button class="btn primary" type="button" id="open-tester-button"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M20 6 9 17l-5-5"/></svg>测试 API</button></div></div><div class="callout green" style="margin-bottom:15px"><span class="callout-icon">✓</span><div><strong>先测当前参数，再保存。</strong>测试请求不会写入配置；失败会显示原因、耗时与可重试建议。</div></div><div class="grid cols-2"><article class="card"><div class="card-head"><div><h3>API 模型</h3><p id="api-count">读取中…</p></div><button class="btn small" type="button" id="add-api-button">新增</button></div><div class="list" id="api-providers">__API_ROWS__</div></article><article class="card"><div class="card-head"><div><h3>本地 / 网页模型</h3><p>本地模型用于协作；网页是可选最后辅助</p></div><div class="actions"><button class="btn small" type="button" id="add-local-button">新增本地</button><button class="btn small" type="button" id="add-web-button">新增网页</button><button class="btn small" type="button" id="scan-local-button">扫描本机</button></div></div><div class="list" id="local-providers">__LOCAL_ROWS__</div><div style="height:12px"></div><div class="list" id="web-providers">__WEB_ROWS__</div></article></div></section>
<section id="view-fusion" class="view"><div class="page-head"><div><div class="eyebrow">Fusion assist</div><h1>Fusion</h1><p class="sub">Fusion 负责只读调查、批量阅读与局部杂活。开启不等于已被委派；这里区分配置、可委派与实际调用。</p></div><div class="actions"><button class="btn primary" type="button" id="save-fusion-button">保存配置</button></div></div><div class="grid cols-2" style="margin-bottom:15px"><article class="card"><div class="card-head"><div><h3>能力状态</h3><p>配置与真实调用分开判断</p></div><span class="tag __FUSION_TAG__" id="fusion-state-tag">__FUSION_BADGE__</span></div><div class="list"><div class="row"><div class="row-main"><span class="row-icon">1</span><div><strong>Provider 可解析</strong><small id="fusion-provider-detail">读取中…</small></div></div><span class="tag neutral" id="fusion-provider-tag">检查</span></div><div class="row"><div class="row-main"><span class="row-icon">2</span><div><strong>最近委派</strong><small id="fusion-recent-detail">读取中…</small></div></div><span class="tag neutral">证据</span></div><div class="row"><div class="row-main"><span class="row-icon">3</span><div><strong>失败回流</strong><small>调用失败会写入诊断记录，并在页面展示</small></div></div><span class="tag green">可见</span></div></div></article><article class="card"><div class="card-head"><div><h3>配置</h3><p>留空 Provider 时按 API → 本地自动选择</p></div></div><div class="form"><div class="field full"><div class="switch-row"><div><strong>启用 Fusion</strong><small>仅允许调用，不会自动执行</small></div><label class="switch"><input id="fusion-enabled" type="checkbox" data-dirty><span class="slider"></span></label></div></div><div class="field full"><label for="fusion-provider">Provider</label><div class="custom-select" data-select-for="fusion-provider"><select id="fusion-provider" data-dirty></select></div></div><div class="field"><label for="fusion-mode">工具模式</label><div class="custom-select" data-select-for="fusion-mode"><select id="fusion-mode" data-dirty><option value="readonly">只读</option><option value="coding">可修改</option></select></div></div><div class="field"><label for="fusion-steps">最大步骤</label><input id="fusion-steps" type="number" min="1" max="20" data-dirty></div></div></article></div><div class="grid cols-2" style="margin-bottom:15px"><article class="card"><div class="card-head"><div><h3>最近调用证据</h3><p>来自本机 fusion-trace.jsonl，只读展示</p></div><span class="tag neutral" id="fusion-recent">待检查</span></div><div class="preview-box" id="fusion-evidence" style="padding:12px;border:1px dashed var(--line);border-radius:11px;color:var(--ink-2);background:var(--panel-2);font:11px/1.7 var(--mono);white-space:pre-wrap">读取中…</div></article><article class="card"><div class="card-head"><div><h3>为什么主 Agent 没调用？</h3><p>按常见原因排序，不把开关当结论</p></div><span class="tag neutral">诊断</span></div><div class="list"><div class="row"><div class="row-main"><span class="row-icon">1</span><div><strong>任务未达到委派边界</strong><small>主 Agent 自行判断，不是关键词自动触发</small></div></div><span class="tag neutral">常见</span></div><div class="row"><div class="row-main"><span class="row-icon">2</span><div><strong>Skill 未被当前宿主加载</strong><small>Host 未重启或 Skill 未安装到该宿主</small></div></div><span class="tag neutral">可修复</span></div><div class="row"><div class="row-main"><span class="row-icon">3</span><div><strong>调用失败但旧页面未展示</strong><small>新页面会显示 trace、错误类型与重试入口</small></div></div><span class="tag amber">已改进</span></div></div></article></div></section>
<section id="view-commander" class="view"><div class="page-head"><div><div class="eyebrow">Review commander</div><h1>审查官</h1><p class="sub">审查官不是常驻进程；只有主流程明确触发、任务范围需要独立复核时才会启动。</p></div><div class="actions"><button class="btn primary" type="button" id="save-commander-button">保存配置</button></div></div><div class="grid cols-3" style="margin-bottom:15px"><article class="card stat"><div class="stat-top"><span>审查官配置</span><span class="tag __COMMANDER_TAG__" id="commander-state-tag">__COMMANDER_BADGE__</span></div><div class="stat-value" style="font-size:23px" id="commander-state">__COMMANDER_BADGE__</div><div class="stat-foot"><span>不等于已触发</span></div></article><article class="card stat"><div class="stat-top"><span>最近调用</span><span class="tag neutral">证据</span></div><div class="stat-value" style="font-size:22px" id="commander-recent">待检查</div><div class="stat-foot"><span>需要主流程触发</span></div></article><article class="card stat"><div class="stat-top"><span>调用入口</span><span class="tag neutral">入口</span></div><div class="stat-value" style="font-size:20px">主流程</div><div class="stat-foot"><span>不会因配置自动启动</span></div></article></div><div class="grid cols-2"><article class="card"><div class="card-head"><div><h3>配置</h3><p>只有 API 或本地模型可参与审查</p></div></div><div class="form"><div class="field full"><div class="switch-row"><div><strong>启用审查官</strong><small>允许主流程请求独立审查</small></div><label class="switch"><input id="commander-enabled" type="checkbox" data-dirty><span class="slider"></span></label></div></div><div class="field"><label for="commander-terminal">终端程序</label><input id="commander-terminal" data-dirty></div><div class="field"><label for="commander-max">最多子 Agent</label><div class="custom-select" data-select-for="commander-max"><select id="commander-max" data-dirty><option>1</option><option>2</option><option>3</option><option>4</option><option>5</option></select></div></div></div></article><article class="card"><div class="card-head"><div><h3>触发检查</h3><p>这里只展示事实，不伪造“已审查”</p></div><span class="tag neutral" id="commander-check-tag">待检查</span></div><div class="preview-box" id="commander-check" style="padding:12px;border:1px dashed var(--line);border-radius:11px;color:var(--ink-2);background:var(--panel-2);font:11px/1.7 var(--mono);white-space:pre-wrap">如果最近没有调用记录，页面会说明“缺少证据”，而不是断言审查官坏了。</div></article></div></section>
<section id="view-sessions" class="view"><div class="page-head"><div><div class="eyebrow">Session bus</div><h1>会话协作</h1><p class="sub">可控开启跨 Agent 沟通协助（如 Claude Code ↔ Antigravity CLI / Codex / Pi）。默认有明确协作目标、只读安全，不乱聊天。</p></div><div class="actions"><button class="btn primary" type="button" id="save-messages-button">保存协作设置</button><button class="btn" type="button" id="refresh-sessions-button"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M20 11a8 8 0 1 0-2.34 5.66"/><path d="M20 4v7h-7"/></svg>刷新会话</button><button class="btn" type="button" id="probe-button">测试连通</button></div></div><article class="card" style="margin-bottom:15px"><div class="card-head"><div><h3>跨 Agent 协作总开关与原生 MCP 工具</h3><p>开启后支持不同宿主互相求助复核；关闭后 Hook 与 MCP 协作全部静默停用</p></div><div class="actions"><button class="btn small" type="button" id="register-mcp-antigravity">接入 Antigravity MCP</button><button class="btn small" type="button" id="register-mcp-claude">接入 Claude MCP</button></div></div><div class="form"><div class="field"><div class="switch-row"><div><strong>启用跨 Agent 会话协作</strong><small>总开关：允许本机已接入 Agent 互通协作消息</small></div><label class="switch"><input id="messages-enabled" type="checkbox" data-dirty><span class="slider"></span></label></div></div><div class="field"><div class="switch-row"><div><strong>允许实时 CLI 唤醒协作</strong><small>开启后支持 Antigravity CLI ↔ Claude Code / Codex 直接同步拿回只读协助回复</small></div><label class="switch"><input id="messages-live" type="checkbox" data-dirty><span class="slider"></span></label></div></div></div></article><div class="callout green" style="margin-bottom:15px"><span class="callout-icon">✓</span><div><strong>自动刷新 <span id="refresh-count">10</span> 秒。</strong>近期在线会话会直接出现；切换全部历史时仍可显式选择旧会话。</div></div><div class="grid cols-2"><article class="card"><div class="card-head"><div><h3>在线会话</h3><p id="session-count">读取中…</p></div><span class="tag green">LIVE</span></div><div class="table-wrap"><table class="table"><thead><tr><th>会话</th><th>宿主</th><th>状态</th><th>心跳</th></tr></thead><tbody id="peer-rows">__PEER_ROWS__</tbody></table></div></article><article class="card dark"><div class="card-head"><div><h3>连通检测</h3><p>发送一条只读 PROBE，等待关联回复</p></div><span class="tag green" id="probe-tag">待测试</span></div><div class="form"><div class="field full"><label for="probe-sender" style="color:#dce3ea">发起会话</label><div class="custom-select" data-select-for="probe-sender"><select id="probe-sender"></select></div></div><div class="field full"><label for="probe-target" style="color:#dce3ea">目标会话</label><div class="custom-select" data-select-for="probe-target"><select id="probe-target"></select></div></div></div><div class="preview-box" id="probe-preview" style="margin-top:14px;padding:12px;border:1px dashed rgba(255,255,255,.16);border-radius:11px;color:#aab5c0;background:rgba(255,255,255,.04);font:11px/1.7 var(--mono);white-space:pre-wrap">尚未发送。点击右上角“测试连通”，结果会保留在这里。</div></article></div></section>
<section id="view-voice" class="view"><div class="page-head"><div><div class="eyebrow">Adaptive Voice &amp; Memory Skill</div><h1>外装记忆系统与输出风格</h1><p class="sub">记忆与人物肖像已独立为外装 Skill（adaptive-voice），不内置于 AgentRelay 本体。可在此一键安装、打开独立双栏工作台、关闭写入（只读）或彻底移除。</p></div><div class="actions"><button class="btn primary" type="button" id="save-voice-mode-button">保存输出风格</button></div></div><article class="card" style="margin-bottom:15px" id="ext-mem-card"><div class="card-head"><div><h3>外装记忆与人物肖像 Skill（adaptive-voice）</h3><p id="ext-mem-desc">正在检查外装记忆系统状态…</p></div><span class="tag neutral" id="ext-mem-tag">检测中</span></div><div class="actions" id="ext-mem-actions"></div></article><div class="grid cols-2" style="margin-bottom:15px"><article class="card"><div class="card-head"><div><h3>输出风格模式</h3><p>与 /adaptive-voice 命令、自然语言切换共用同一配置</p></div><span class="tag blue" id="voice-mode-tag">normal</span></div><div class="form"><div class="field full"><label for="voice-mode-select">当前风格</label><div class="custom-select" data-select-for="voice-mode-select"><select id="voice-mode-select" data-dirty><option value="normal">normal · 正常输出</option><option value="eli5">eli5 · 5岁能懂（大白话+生活例子）</option><option value="expert">expert · 专业高密度术语</option><option value="adaptive">adaptive · 按已同意保存的人物画像表达</option></select></div></div></div><p class="hint" id="voice-profile-path" style="margin-top:12px">画像路径：读取中…</p></article><article class="card"><div class="card-head"><div><h3>画像进化候选池</h3><p>重复出现 ≥3 次的表达偏好才会列在这里，等你一键采纳或拒绝</p></div><span class="tag neutral" id="voice-cand-count">0 条待确认</span></div><div id="voice-candidates" class="list"><div class="empty-state">目前没有达到阈值的待确认候选。</div></div></article></div><article class="card"><div class="card-head"><div><h3>明确同意保存的人物画像（Markdown）</h3><p>不记录密码/token/密钥，不从年龄或职业臆测能力；保存前自动留底可随时撤销</p></div><div class="actions"><button class="btn small" type="button" id="undo-voice-profile-button">撤销上次修改</button><button class="btn small primary" type="button" id="save-voice-profile-button">保存画像</button></div></div><div class="form"><div class="field full"><textarea id="voice-profile-editor" rows="9" style="width:100%;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--panel-2);color:var(--ink);font:12.5px/1.65 var(--mono)" placeholder="# 用户明确同意保存的表达画像&#10;&#10;## 称呼&#10;...&#10;&#10;## 表达风格&#10;先给结论再展开细节"></textarea></div><div class="field full"><div class="switch-row"><div><strong>我明确同意保存上述人物画像</strong><small>不勾选时点击保存不会改动画像文件</small></div><label class="switch"><input id="voice-profile-consent" type="checkbox"><span class="slider"></span></label></div></div></div></article></section>
<section id="view-memory" class="view"><div id="ext-mem-embed-wrap" style="width:100%"><div id="ext-mem-embed-loading" class="card"><div class="empty-state">正在加载外装记忆与人物肖像完整工作台…</div></div><iframe id="ext-mem-iframe" title="Adaptive Memory 人物肖像与全局记忆中心" style="display:none;width:100%;height:calc(100vh - 118px);min-height:700px;border:1px solid var(--line);border-radius:14px;background:#0b1020"></iframe></div></section>
<section id="view-closed" class="view"><div class="closed-screen"><div><div class="closed-mark">✓</div><h2>配置服务已安全关闭</h2><p>所有已保存的设置都保留在本机。这个页面不会再向后台发请求，可以放心关闭浏览器标签页。</p><code class="closed-command">python3 install.py --skips-install</code><p class="hint">需要再次配置时，回到终端运行上面的命令重新启动。</p></div></div></section>
</main></div>
<div class="dirtybar" id="dirtybar"><span><i class="dirty-dot"></i>有未保存的修改</span><div class="actions"><button class="btn small" type="button" onclick="discardChanges()">取消</button><button class="btn small primary" type="button" onclick="saveAll()">保存修改</button></div></div>
<div class="modal-backdrop" id="tester-modal" role="dialog" aria-modal="true" aria-labelledby="tester-title"><div class="modal"><div class="modal-head"><div><h3 id="tester-title">测试 Provider</h3><p>使用当前表单参数执行，不会先保存，也不会回显密钥。</p></div><button class="icon-btn" type="button" onclick="closeTester()" aria-label="关闭"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div><div class="modal-body"><div class="form"><input id="test-kind" type="hidden" value="api"><div class="field full"><label for="test-id">Provider 别名</label><input id="test-id" placeholder="选择已保存的 Provider，或填写一个测试别名"></div><div class="field full"><label for="test-endpoint">API 地址</label><input id="test-endpoint" class="mono" placeholder="https://example.com/v1"></div><div class="field"><label for="test-model">模型名称</label><input id="test-model" class="mono" placeholder="model-name"></div><div class="field" id="test-format-field"><label for="test-format">消息格式</label><div class="custom-select" data-select-for="test-format"><select id="test-format"><option value="chat" selected>Chat Completions</option><option value="responses">Responses</option><option value="anthropic">Anthropic</option></select></div></div><div class="field full" id="test-key-field"><label for="test-key">API Key</label><div class="field-wrap"><input id="test-key" type="password" placeholder="留空表示使用已保存的密钥"><button class="icon-btn" type="button" onclick="toggleKey(this)" aria-label="显示密钥">◎</button></div><small>留空时由服务端读取已保存密钥；测试不会写入配置。</small></div></div><div class="test-summary" id="test-summary"></div><div class="result" id="test-result" role="status" aria-live="polite"><div class="result-head"><strong id="test-result-title">运行结果</strong><span class="mono" id="test-result-meta"></span></div><div class="result-body" id="test-result-body"></div></div></div><div class="modal-foot"><span class="hint" style="margin:0">失败不会保存坏配置。</span><div class="actions"><button class="btn" type="button" onclick="runApiTest('connect')">只测连接</button><button class="btn primary" id="test-chat-button" type="button" onclick="runApiTest('chat')">测试完整对话</button></div></div></div></div>
<div class="modal-backdrop" id="provider-modal" role="dialog" aria-modal="true" aria-labelledby="provider-title"><div class="modal"><div class="modal-head"><div><h3 id="provider-title">编辑 Provider</h3><p>保存后才会写入配置；测试按钮不会修改现有条目。</p></div><button class="icon-btn" type="button" onclick="closeProviderEditor()" aria-label="关闭"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div><div class="modal-body"><div class="form"><input id="p-kind" type="hidden" value="api"><div class="field"><label for="p-id">Provider 别名</label><input id="p-id" class="mono" placeholder="例如 kimi-api"></div><div class="field"><label for="p-name">显示名称</label><input id="p-name" placeholder="例如 Kimi API"></div><div class="field full" id="p-endpoint-field"><label for="p-endpoint">API 地址</label><input id="p-endpoint" class="mono" placeholder="https://example.com/v1"></div><div class="field" id="p-model-field"><label for="p-model">模型名称</label><input id="p-model" class="mono" placeholder="model-name"></div><div class="field" id="p-format-field"><label for="p-format">消息格式</label><div class="custom-select" data-select-for="p-format"><select id="p-format"><option value="chat">Chat Completions</option><option value="responses">Responses</option><option value="anthropic">Anthropic</option></select></div></div><div class="field full" id="p-key-field"><label for="p-key">API Key</label><input id="p-key" type="password" placeholder="留空保留已保存密钥"></div><div class="field full" id="p-url-field" style="display:none"><label for="p-url">网页地址</label><input id="p-url" class="mono" placeholder="https://chat.example.com/"></div><div class="field full"><div class="switch-row"><div><strong>启用</strong><small>停用后不会被自动选择</small></div><label class="switch"><input id="p-enabled" type="checkbox" checked><span class="slider"></span></label></div></div></div></div><div class="modal-foot"><button class="btn danger" id="delete-provider-button" type="button" onclick="deleteProvider()">删除</button><div class="actions"><button class="btn" type="button" onclick="closeProviderEditor()">取消</button><button class="btn primary" id="save-provider-button" type="button" onclick="saveProvider()">保存</button></div></div></div></div>
<div class="close-overlay" id="close-overlay" role="dialog" aria-modal="true" aria-labelledby="close-title"><div class="close-card"><h2 id="close-title">正在安全关闭</h2><p>先停止本地服务，再确认页面连接断开。不会再出现后台结束了、页面还悬着的状态。</p><div class="close-steps"><div class="close-step active" id="close-step-1"><span class="step-mark">1</span>停止本地配置服务</div><div class="close-step" id="close-step-2"><span class="step-mark">2</span>确认未保存修改</div><div class="close-step" id="close-step-3"><span class="step-mark">3</span>显示最终关闭状态</div></div></div></div>
<div class="toast-stack" id="toasts" aria-live="polite"></div>
<div class="modal-backdrop" id="ext-mem-remove-modal" role="dialog" aria-modal="true"><div class="modal"><div class="modal-head"><div><h3>移除外装记忆 Skill</h3><p>移除外装 Skill 后将立刻停止所有记忆写入，并从启动菜单移除「选项 3」。请选择如何处理已有记忆读取权限与本地数据：</p></div><button class="icon-btn" type="button" onclick="$('#ext-mem-remove-modal').classList.remove('show')" aria-label="关闭">✕</button></div><div class="modal-body"><div class="list"><div class="row"><div class="row-main"><div><strong>方案 A：移除写入与外装，但保留记忆读取权限与本地数据（推荐）</strong><small>Agent 仍可只读历史记忆，数据完整保留在本地，绝不丢失。</small></div></div><button class="btn" type="button" onclick="execExtMemoryAction('remove',{keep_read:true,purge_all:false})">保留读取</button></div><div class="row"><div class="row-main"><div><strong>方案 B：移除全部 Hook 与规则，仅在磁盘留存历史文件</strong><small>Agent 不再读写记忆，但 ~/.local-assistant/core 文件夹不被删除。</small></div></div><button class="btn" type="button" onclick="execExtMemoryAction('remove',{keep_read:false,purge_all:false})">仅留文件</button></div><div class="row"><div class="row-main"><div><strong style="color:#c83e4d">方案 C：彻底根除（连同本地记忆文件一并干净删除）</strong><small>高危不可逆：停止守护、清理所有 Hook/规则，并永久删除本地记忆目录。</small></div></div><button class="btn danger" type="button" onclick="confirmPurgeExtMemory()">彻底根除</button></div></div></div></div></div>
<script>
const INITIAL=__SNAPSHOT__;
let state=INITIAL.config;
let savedState=INITIAL.config;
let counts=INITIAL.counts;
let dirty=false;
let refreshTimer=null;
let countdown=10;
const labels={overview:"总览",agents:"Agent 接入",models:"模型与 API",fusion:"Fusion",commander:"审查官",sessions:"会话协作",voice:"风格与画像",memory:"记忆与肖像",closed:"已关闭"};
const icons={overview:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',agents:'<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',models:'<path d="M4 7h16M7 4v6M17 14v6M4 17h16"/><circle cx="7" cy="17" r="1.5"/><circle cx="17" cy="7" r="1.5"/>',fusion:'<circle cx="6" cy="12" r="3"/><circle cx="18" cy="6" r="3"/><circle cx="18" cy="18" r="3"/><path d="m8.6 10.5 6.8-3M8.6 13.5l6.8 3"/>',commander:'<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',sessions:'<path d="M21 15a4 4 0 0 1-4 4H8l-5 3V7a4 4 0 0 1 4-4h10a4 4 0 0 1 4 4z"/><path d="M8 9h8M8 13h5"/>'};
function $(s,r=document){return r.querySelector(s)} function $$(s,r=document){return [...r.querySelectorAll(s)]}
function esc(v){return String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
function setupSelects(root=document){
  $$(".custom-select",root).forEach(wrapper=>{
    if(wrapper.dataset.ready)return;
    const select=$("select",wrapper);
    if(!select)return;
    wrapper.dataset.ready="1";
    const trigger=document.createElement("button");
    trigger.type="button";
    trigger.className="select-trigger";
    trigger.setAttribute("aria-haspopup","listbox");
    trigger.setAttribute("aria-expanded","false");
    trigger.innerHTML='<span class="select-value"></span><svg class="select-caret" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m6 9 6 6 6-6"/></svg>';
    const menu=document.createElement("div");
    menu.className="select-menu";
    menu.setAttribute("role","listbox");
    wrapper.appendChild(trigger);
    wrapper.appendChild(menu);
    const update=()=>{
      const options=[...select.options];
      const current=select.selectedIndex>=0?select.options[select.selectedIndex]:null;
      $(".select-value",trigger).textContent=current?current.textContent:"—";
      trigger.disabled=select.disabled;
      menu.innerHTML=options.map((option,index)=>'<button type="button" class="select-option" role="option" data-index="'+index+'" aria-selected="'+(index===select.selectedIndex?"true":"false")+'"><span class="select-option-label">'+esc(option.textContent)+'</span><svg class="check" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="M20 6 9 17l-5-5"/></svg></button>').join("");
    };
    wrapper._syncSelect=update;
    const close=()=>{wrapper.classList.remove("open");trigger.setAttribute("aria-expanded","false")};
    const openMenu=()=>{$$(".custom-select.open").forEach(other=>{if(other!==wrapper){other.classList.remove("open");$(".select-trigger",other)?.setAttribute("aria-expanded","false")}});wrapper.classList.add("open");trigger.setAttribute("aria-expanded","true");const active=$('.select-option[aria-selected="true"]',menu);(active||$(".select-option",menu))?.focus()};
    trigger.addEventListener("click",event=>{event.preventDefault();wrapper.classList.contains("open")?close():openMenu()});
    trigger.addEventListener("keydown",event=>{if(["ArrowDown","Enter"," "].includes(event.key)){event.preventDefault();openMenu()}});
    menu.addEventListener("click",event=>{const option=event.target.closest(".select-option");if(!option)return;const index=Number(option.dataset.index);if(select.selectedIndex!==index){select.selectedIndex=index;select.dispatchEvent(new Event("change",{bubbles:true}))}update();close();trigger.focus()});
    menu.addEventListener("keydown",event=>{const options=[...$$(".select-option",menu)];const current=options.indexOf(document.activeElement);if(event.key==="Escape"){event.preventDefault();close();trigger.focus();return}if(event.key==="Enter"||event.key===" "){event.preventDefault();document.activeElement.click();return}if(event.key==="ArrowDown"||event.key==="ArrowUp"){event.preventDefault();const step=event.key==="ArrowDown"?1:-1;options[(current+step+options.length)%options.length]?.focus()}});
    update();
  });
}
function syncSelects(root=document){$$(".custom-select",root).forEach(wrapper=>wrapper._syncSelect&&wrapper._syncSelect())}
document.addEventListener("click",event=>{if(!event.target.closest(".custom-select"))$$(".custom-select.open").forEach(wrapper=>{wrapper.classList.remove("open");$(".select-trigger",wrapper)?.setAttribute("aria-expanded","false")})});
function go(name){if(!labels[name])return;$$(".view").forEach(n=>n.classList.toggle("active",n.id==="view-"+name));$$("#nav button").forEach(n=>n.classList.toggle("active",n.dataset.goto===name));$("#crumb").textContent=labels[name];window.scrollTo({top:0,behavior:"smooth"});if(name==="sessions")startCountdown()}
function toast(message,type="success"){const stack=$("#toasts");const n=document.createElement("div");n.className="toast "+type;n.innerHTML='<span class="toast-mark"></span><span>'+esc(message)+'</span>';stack.appendChild(n);setTimeout(()=>{n.style.opacity="0";setTimeout(()=>n.remove(),220)},3400)}
function showError(title,detail){$("#error-title").textContent=title;$("#error-text").textContent=detail||"";$("#error-banner").classList.add("show")}
function hideError(){$("#error-banner").classList.remove("show")}
async function api(path,options={}){const response=await fetch(path,{headers:{"Content-Type":"application/json"},...options});let data={};try{data=await response.json()}catch(_){data={error:"服务返回了非 JSON 响应"}}if(!response.ok)throw Error(data.error||"请求失败（HTTP "+response.status+"）");return data}
function markDirty(){dirty=true;$("#dirtybar").classList.add("show")}
function setDirty(v){dirty=v;$("#dirtybar").classList.toggle("show",v)}
function saveAll(){const active=$(".view.active")?.id||"";if(active==="view-fusion")return $("#save-fusion-button").click();if(active==="view-commander")return $("#save-commander-button").click();if(active==="view-sessions")return $("#save-messages-button").click();toast("当前页面没有可直接保存的字段，请先切换到 Fusion、审查官或会话协作。","info")}
function discardChanges(){setDirty(false);state=savedState;render();toast("已恢复为最近一次保存的状态。","info")}
$$("[data-goto]").forEach(b=>b.addEventListener("click",()=>go(b.dataset.goto)));
/* navigation is rendered server-side */
$$("#nav button").forEach(b=>b.addEventListener("click",()=>go(b.dataset.goto)));
$$("[data-dirty]").forEach(n=>{n.addEventListener("input",markDirty);n.addEventListener("change",markDirty)});
function providerList(items,kind){if(!items.length)return '<div class="empty-state">尚未配置。</div>';return items.map(p=>'<div class="provider-row"><div class="provider-main"><strong>'+esc(p.name||p.id)+'</strong><small class="mono">'+esc(p.endpoint||p.base_url||p.url||p.model||"")+'</small></div><div class="provider-actions"><span class="tag '+(p.enabled===false?"neutral":"green")+'">'+(p.enabled===false?"停用":"启用")+'</span>'+(kind==="web"?'':'<button class="btn small" type="button" data-test-kind="'+kind+'" data-test-id="'+esc(p.id)+'">测试</button>')+'<button class="btn small" type="button" data-edit-kind="'+kind+'" data-edit-id="'+esc(p.id)+'">编辑</button></div></div>').join("")}
function renderProviders(){const apiItems=state.api_providers||[],localItems=state.local_providers||[],webItems=state.web_providers||[];$("#api-providers").innerHTML=providerList(apiItems,"api");$("#local-providers").innerHTML=providerList(localItems,"local");$("#web-providers").innerHTML=providerList(webItems,"web");$("#api-count").textContent=apiItems.length+" 个 API · "+localItems.length+" 个本地 · "+webItems.length+" 个网页";$$("[data-test-kind]").forEach(b=>b.addEventListener("click",()=>{const kind=b.dataset.testKind;const id=b.dataset.testId;const item=[...apiItems,...localItems,...webItems].find(p=>p.id===id)||{};openTester(id,item.endpoint||item.base_url||item.url||"",item.model||"",kind,item.format||"chat")}));$$("[data-edit-kind]").forEach(b=>b.addEventListener("click",()=>{const kind=b.dataset.editKind;const id=b.dataset.editId;const item=[...apiItems,...localItems,...webItems].find(p=>p.id===id)||{};openProviderEditor(kind,item)}))}
function renderAgents(){const items=Object.values(state.agents||{});$("#agent-list").innerHTML=items.length?items.map(a=>'<div class="row"><div class="row-main"><span class="row-icon">'+esc((a.label||a.id||"?").slice(0,1))+'</span><div><strong>'+esc(a.label||a.id)+'</strong><small>'+esc(a.level_note||"")+'</small></div></div><div class="row-end"><span class="tag '+(a.relay_installed?"green":"neutral")+'">'+(a.relay_installed?"已接入":"未接入")+'</span><span class="tag '+(a.detected?"blue":"neutral")+'">'+(a.detected?"已安装":"未发现")+'</span>'+(a.relay_installed?'<button class="btn small danger" type="button" data-agent-action="disconnect" data-agent-id="'+esc(a.id)+'">移除接入</button>':'<button class="btn small primary" type="button" data-agent-action="connect" data-agent-id="'+esc(a.id)+'">接入</button>')+'</div></div>').join(""):'<div class="empty-state">尚未读取到 Agent 信息。</div>';$$("[data-agent-action]").forEach(button=>button.addEventListener("click",()=>changeAgent(button.dataset.agentAction,button.dataset.agentId,button)))}
async function changeAgent(action,id,button){const labels={connect:"接入",disconnect:"移除接入"};const item=(state.agents||{})[id]||{};if(action==="disconnect"&&!confirm("确认移除 "+(item.label||id)+" 的 AgentRelay 接入？\\n\\n只会移除 AgentRelay 自己的 Hook 和 Skill 文件，先备份，不影响其他配置。"))return;button.disabled=true;const original=button.textContent;button.textContent="处理中…";try{const data=await api("/api/agents/"+action,{method:"POST",body:JSON.stringify({id})});state=data.config;savedState=data.config;render();toast((data.result||{}).message||("已"+labels[action]))}catch(error){showError(labels[action]+"失败",error.message);toast(error.message,"error")}finally{button.disabled=false;button.textContent=original}}
function evidenceLines(kind){const e=(state.evidence||{})[kind]||{};const rows=e.recent||[];if(!rows.length)return "缺少最近调用证据。这里不会把配置开启当成已工作。";return rows.map(r=>{const bits=[r.event||r.type||"事件",r.status||"",r.error||"",r.at||""].filter(Boolean);return bits.join(" · ")}).join(String.fromCharCode(10))}
function renderMode(){const saved=!!state.config_saved;const mode=state.config_mode==="first_run"||state.config_mode==="existing"?state.config_mode:(saved?"existing":"first_run");const existing=mode==="existing",c=state.commander||{},f=state.fusion||{};const bar=$("#mode-bar"),badge=$("#mode-badge");bar.className="modebar "+(existing?"existing":"first-run");badge.className="tag "+(existing?"green":"amber");badge.textContent=existing?"现有配置":"首次初始化";$("#mode-title").textContent=existing?"现有配置 · 正在修改":"首次初始化";$("#mode-detail").textContent=existing?"已读取本机配置；安装器只更新文件，不会重置审查官或 Fusion。":"这是第一次打开配置页；下面是新的默认值，保存后才会写入本机。";$("#mode-summary").textContent="审查官："+(c.enabled?"开启":"关闭")+" · 终端 "+(c.terminal_path||c.terminal||"codex")+" · 最多 "+(c.max_agents||5)+" 个子 Agent | Fusion："+(f.enabled!==false?"启用":"停用")+" · Provider "+(f.provider_id||"自动选择")+" · "+((f.tool_mode||"readonly")==="readonly"?"只读":"可修改")}
function renderFusion(){const f=state.fusion||{};$("#fusion-enabled").checked=f.enabled!==false;$("#fusion-mode").value=f.tool_mode||"readonly";syncSelects();$("#fusion-steps").value=f.max_steps||8;const sel=$("#fusion-provider");const options=[];options.push('<option value="">自动：API → 本地</option>');["api","local","web"].forEach(kind=>{const items=state[kind+"_providers"]||[];items.forEach(p=>options.push('<option value="'+kind+':'+esc(p.id)+'">'+esc(p.name||p.id)+' · '+kind+':'+esc(p.id)+'</option>'))});if(f.provider_id&&!options.some(option=>option.includes('value="'+esc(f.provider_id)+'"')))options.push('<option value="'+esc(f.provider_id)+'">'+esc(f.provider_id)+'（已失效）</option>');sel.innerHTML=options.join("");sel.value=f.provider_id||"";const fs=state.fusion_state||{};const ready=!!fs.delegable;$("#fusion-state-tag").className="tag "+(ready?"green":"amber");$("#fusion-state-tag").textContent=ready?"可委派":"待检查";$("#fusion-provider-detail").textContent=(f.provider_id||"自动选择")+" · "+(fs.reason||"未检查");$("#fusion-recent-detail").textContent=evidenceLines("fusion").split(String.fromCharCode(10))[0]||"缺少最近调用证据";$("#fusion-recent").textContent=((state.evidence||{}).fusion||{}).count?((state.evidence.fusion.count+" 条 trace")):"无证据";$("#fusion-evidence").textContent=evidenceLines("fusion")}
function renderCommander(){const c=state.commander||{};const executable=[...(state.api_providers||[]),...(state.local_providers||[])].some(p=>p.enabled!==false);$("#commander-enabled").checked=!!c.enabled;$("#commander-terminal").value=c.terminal_path||c.terminal||"codex";$("#commander-max").value=String(c.max_agents||5);syncSelects();$("#commander-state").textContent=c.enabled?"已开启":"已关闭";$("#commander-state-tag").className="tag "+(c.enabled?"green":"neutral");$("#commander-state-tag").textContent=c.enabled?"已开启":"已关闭";const evidence=(state.evidence||{}).commander||{};$("#commander-recent").textContent=evidence.count?(evidence.count+" 条事件"):"缺少证据";$("#commander-check").textContent=(executable?"":"没有启用的 API 或本地模型，审查官不会实际执行。 "+String.fromCharCode(10))+evidenceLines("commander")}
function renderPeers(){const peers=state.message_agents||[];$("#peer-rows").innerHTML=peers.length?peers.map(peer=>'<tr><td><div class="session-name"><span class="avatar">'+esc(String(peer.host||"").toUpperCase().slice(0,2))+'</span><div><strong>'+esc(peer.display_name||peer.name||peer.address)+'</strong><small>'+esc(peer.workspace||"")+'</small></div></div></td><td>'+esc(peer.host)+'</td><td><span class="tag '+(peer.live?"green":"neutral")+'">'+esc(peer.state||"unknown")+'</span></td><td>'+esc(Math.round(peer.age_seconds||0))+'s</td></tr>').join(""):'<tr><td colspan="4"><div class="empty-state">暂无近期心跳。启动 Agent 会话后会自动出现。</div></td></tr>';$("#session-count").textContent=peers.length+" 个近期会话";$("#stat-online").textContent=String(peers.length).padStart(2,"0");$("#hero-online").textContent=peers.length+" 个近期会话";$("#online-pill").textContent=peers.length;const sender=$("#probe-sender"),target=$("#probe-target"),senderValue=sender.value,targetValue=target.value,opts=peers.map(p=>'<option value="'+esc(p.address)+'">'+esc(p.display_name||p.address)+'</option>').join("");sender.innerHTML=opts||'<option value="">暂无会话</option>';target.innerHTML=opts||'<option value="">暂无会话</option>';if(senderValue)sender.value=senderValue;if(targetValue)target.value=targetValue;else if(peers.length>1)target.selectedIndex=1;syncSelects();const overview=$("#overview-peers");overview.innerHTML=peers.length?peers.slice(0,4).map(p=>'<div class="row"><div class="row-main"><span class="row-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/></svg></span><div><strong>'+esc(p.display_name||p.name||p.address)+'</strong><small>'+esc(p.host)+' · '+esc(p.workspace||"")+'</small></div></div><span class="tag green">'+esc(p.state||"online")+'</span></div>').join(""):'<div class="empty-state">暂无近期会话。</div>'}
function renderModelsOverview(){const items=[...(state.api_providers||[]),...(state.local_providers||[]),...(state.web_providers||[])];$("#stat-providers").textContent=String(items.length).padStart(2,"0");$("#overview-models").innerHTML=items.length?items.slice(0,4).map(p=>'<div class="row"><div class="row-main"><span class="row-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M4 7h16M7 4v6M17 14v6M4 17h16"/></svg></span><div><strong>'+esc(p.name||p.id)+'</strong><small class="mono">'+esc(p.model||p.endpoint||p.url||"")+'</small></div></div><span class="tag '+(p.enabled===false?"neutral":"green")+'">'+(p.enabled===false?"停用":"可用")+'</span></div>').join(""):'<div class="empty-state">尚未配置模型。</div>'}
function renderMessages(){const m=state.messages||{};if($("#messages-enabled"))$("#messages-enabled").checked=m.enabled!==false;if($("#messages-live"))$("#messages-live").checked=m.live_invoke!==false}
function renderVoice(){const vs=state.voice_state||{};const mode=vs.mode||((state.voice||{}).mode)||"normal";if($("#voice-mode-select"))$("#voice-mode-select").value=mode;if($("#voice-mode-tag"))$("#voice-mode-tag").textContent=mode;if($("#voice-profile-path"))$("#voice-profile-path").textContent="画像路径："+(vs.profile_path||"未检测");if($("#voice-profile-editor")&&!$("#voice-profile-editor").matches(":focus"))$("#voice-profile-editor").value=vs.profile_text||"";const list=vs.pending_candidates||[];if($("#voice-cand-count"))$("#voice-cand-count").textContent=list.length+" 条待确认";const box=$("#voice-candidates");if(!box)return;if(!list.length){box.innerHTML='<div class="empty-state">目前没有达到阈值的待确认候选。</div>';return}box.innerHTML=list.map(c=>'<div class="row"><div class="row-main"><span class="row-icon">'+Number(c.occurrences||1)+'</span><div><strong>'+esc(c.field)+'：'+esc(c.proposed)+'</strong><small>依据：'+esc((c.evidence||[]).slice(0,2).join(" / "))+'</small></div></div><div class="actions"><button class="btn small primary" type="button" data-voice-act="accept" data-voice-id="'+esc(c.id)+'">采纳</button><button class="btn small" type="button" data-voice-act="reject" data-voice-id="'+esc(c.id)+'">拒绝</button></div></div>').join("");$$("[data-voice-act]",box).forEach(btn=>btn.addEventListener("click",async()=>{btn.disabled=true;try{const data=await api("/api/voice/candidate",{method:"POST",body:JSON.stringify({action:btn.dataset.voiceAct,id:btn.dataset.voiceId})});state=data.config;savedState=data.config;render();toast(btn.dataset.voiceAct==="accept"?"已采纳并写入画像。":"已拒绝该候选。")}catch(error){showError("处理画像候选失败",error.message);toast(error.message,"error")}finally{btn.disabled=false}}))}
const WIZARD_STEPS=[
  {view:"agents",title:"第 1 / 5 步：接入 Agent 宿主",desc:"选择你想接入的编程助手（Codex、Claude Code、Antigravity、Pi 等），点击“接入”写入 Hook 与 Skill。",tip:"若已接入或暂时不想改，直接点“跳过此步”或“下一步”。"},
  {view:"models",title:"第 2 / 5 步：配置外援模型（可选）",desc:"添加 API 模型或扫描本机 Ollama / LM Studio，供子模型（Fusion）与审查官使用。",tip:"没有外援模型也能使用 Hook 门禁和跨 Agent 协作，可直接跳过。"},
  {view:"fusion",title:"第 3 / 5 步：子模型（Fusion）与审查官",desc:"确认 Fusion 模式（建议默认只读）；需要多角色并行可在左侧“审查官”页按需开启。",tip:"调整后点右上角“保存配置”，或直接跳过。"},
  {view:"sessions",title:"第 4 / 5 步：跨 Agent 协作与 MCP 工具",desc:"选择是否开启跨 Agent 协作与实时 CLI 唤醒，并可一键将 AgentRelay MCP 写入 Antigravity / Claude Code。",tip:"开启后 Antigravity CLI 与 Claude Code 等可按明确目标互相求助复核。"},
  {view:"overview",title:"第 5 / 5 步：完成初始化与体检",desc:"回到总览页检查当前状态；建议点击“运行体检”确认 Hook 与环境正常，之后点右上角完成关闭。",tip:"引导完成后随时可在任意标签页自由修改配置。"}
];
let wizardActive=false,wizardIndex=0;
function renderWizard(){const bar=$("#wizard-bar");if(!bar)return;bar.classList.toggle("show",wizardActive);if(!wizardActive)return;const step=WIZARD_STEPS[wizardIndex]||WIZARD_STEPS[0];$("#wizard-title").textContent="初始化引导 · "+step.title;$("#wizard-desc").textContent=step.desc;$("#wizard-tip").textContent=step.tip;$("#wizard-steps").innerHTML=WIZARD_STEPS.map((s,i)=>'<button type="button" class="wizard-pill '+(i===wizardIndex?"active":i<wizardIndex?"done":"")+'" data-wizard-step="'+i+'">'+(i+1)+'. '+esc(s.title.split("：")[1]||s.title)+'</button>').join("");$$("[data-wizard-step]").forEach(b=>b.addEventListener("click",()=>openWizard(Number(b.dataset.wizardStep))));$("#wizard-prev-button").disabled=wizardIndex<=0;$("#wizard-skip-button").style.display=wizardIndex>=WIZARD_STEPS.length-1?"none":"inline-flex";$("#wizard-next-button").textContent=wizardIndex>=WIZARD_STEPS.length-1?"完成引导":"下一步"}
function openWizard(index=0){wizardActive=true;wizardIndex=Math.max(0,Math.min(WIZARD_STEPS.length-1,index));renderWizard();go(WIZARD_STEPS[wizardIndex].view)}
function exitWizard(notify=true){wizardActive=false;renderWizard();if(notify)toast("已跳出引导，现在可以自由编辑所有配置。","info")}
function render(){renderMode();renderProviders();renderAgents();renderFusion();renderCommander();renderMessages();renderVoice();renderPeers();renderModelsOverview();syncSelects();const fs=state.fusion_state||{};$("#fusion-pill").textContent="Fusion "+(fs.delegable?"可委派":"待检查");$("#stat-fusion-reason").textContent=fs.reason||"未检查";$("#hero-fusion").textContent=fs.reason||"未检查";$("#stat-commander-reason").textContent=(state.commander||{}).enabled?"允许主流程请求审查":"未启用"}
async function refreshConfig(notify=true){try{const data=await api("/api/config");state=data.config;savedState=data.config;render();if(notify)toast("状态已刷新。")}catch(error){showError("刷新失败",error.message);if(notify)toast(error.message,"error")}}
async function refreshPeers(scope="recent"){try{const data=await api("/api/messages/peers?scope="+encodeURIComponent(scope));state.message_agents=data.agents||[];renderPeers();return true}catch(error){showError("读取会话失败",error.message);return false}}
async function saveSettings(payload){const data=await api("/api/settings",{method:"POST",body:JSON.stringify(payload)});state=data.config;savedState=data.config;setDirty(false);render();toast("配置已保存。")}
$("#save-fusion-button").addEventListener("click",async()=>{const button=$("#save-fusion-button");button.disabled=true;try{await saveSettings({fusion:{enabled:$("#fusion-enabled").checked,provider_id:$("#fusion-provider").value,tool_mode:$("#fusion-mode").value,max_steps:Number($("#fusion-steps").value||8),confirm_coding:$("#fusion-mode").value==="coding"}})}catch(error){showError("保存 Fusion 失败",error.message);toast(error.message,"error")}finally{button.disabled=false}});
$("#save-commander-button").addEventListener("click",async()=>{const button=$("#save-commander-button");button.disabled=true;try{await saveSettings({commander:{enabled:$("#commander-enabled").checked,terminal_path:$("#commander-terminal").value.trim()||"codex",max_agents:Number($("#commander-max").value||5)}})}catch(error){showError("保存审查官失败",error.message);toast(error.message,"error")}finally{button.disabled=false}});
$("#save-messages-button").addEventListener("click",async()=>{const button=$("#save-messages-button");button.disabled=true;try{await saveSettings({messages:{enabled:$("#messages-enabled").checked,live_invoke:$("#messages-live").checked}})}catch(error){showError("保存协作设置失败",error.message);toast(error.message,"error")}finally{button.disabled=false}});
$("#save-voice-mode-button").addEventListener("click",async()=>{const button=$("#save-voice-mode-button");button.disabled=true;try{await saveSettings({voice:{mode:$("#voice-mode-select").value}})}catch(error){showError("保存输出风格失败",error.message);toast(error.message,"error")}finally{button.disabled=false}});
$("#save-voice-profile-button").addEventListener("click",async()=>{const button=$("#save-voice-profile-button");button.disabled=true;try{const data=await api("/api/voice/profile",{method:"POST",body:JSON.stringify({text:$("#voice-profile-editor").value,consent:$("#voice-profile-consent").checked})});state=data.config;savedState=data.config;$("#voice-profile-consent").checked=false;render();toast("人物画像已保存（已自动留底可撤销）。")}catch(error){showError("保存人物画像失败",error.message);toast(error.message,"error")}finally{button.disabled=false}});
$("#undo-voice-profile-button").addEventListener("click",async()=>{const button=$("#undo-voice-profile-button");button.disabled=true;try{const data=await api("/api/voice/profile/undo",{method:"POST",body:"{}"});state=data.config;savedState=data.config;render();toast("已撤销上一次画像修改。")}catch(error){showError("撤销画像失败",error.message);toast(error.message,"error")}finally{button.disabled=false}});
async function registerMcp(target,button){button.disabled=true;try{const data=await api("/api/mcp/register",{method:"POST",body:JSON.stringify({target})});toast((data.result||{}).message||"已写入 MCP 配置")}catch(error){showError("MCP 接入失败",error.message);toast(error.message,"error")}finally{button.disabled=false}}
$("#register-mcp-antigravity").addEventListener("click",e=>registerMcp("antigravity",e.currentTarget));
$("#register-mcp-claude").addEventListener("click",e=>registerMcp("claude",e.currentTarget));
$("#start-wizard-button").addEventListener("click",()=>openWizard(0));
$("#wizard-exit-button").addEventListener("click",()=>exitWizard(true));
$("#wizard-prev-button").addEventListener("click",()=>openWizard(wizardIndex-1));
$("#wizard-skip-button").addEventListener("click",()=>openWizard(wizardIndex+1));
$("#wizard-next-button").addEventListener("click",()=>{if(wizardIndex>=WIZARD_STEPS.length-1)exitWizard(true);else openWizard(wizardIndex+1)});
$("#refresh-all-button").addEventListener("click",()=>refreshConfig());
$("#apply-targets-button").addEventListener("click",async()=>{try{await refreshConfig();toast("Agent 接入状态已刷新。")}catch(error){showError("刷新 Agent 失败",error.message)}});
$("#add-api-button").addEventListener("click",()=>openProviderEditor("api",{}));
$("#add-local-button").addEventListener("click",()=>openProviderEditor("local",{}));
$("#add-web-button").addEventListener("click",()=>openProviderEditor("web",{}));
$("#scan-local-button").addEventListener("click",async()=>{const button=$("#scan-local-button");button.disabled=true;try{const data=await api("/api/scan-local",{method:"POST",body:"{}"});toast("发现 "+((data.found||[]).length)+" 个本机服务。");if((data.found||[]).length)openProviderEditor("local",{name:data.found[0].name,endpoint:data.found[0].endpoint,model:(data.found[0].models||[])[0]||""});else showError("没有发现本机模型服务","请确认 Ollama / LM Studio / vLLM 已启动。")}catch(error){showError("扫描失败",error.message);toast(error.message,"error")}finally{button.disabled=false}});
$("#diagnose-button").addEventListener("click",async()=>{try{const data=await api("/api/environment");const fail=(data.checks||[]).filter(c=>!c.ok);toast(fail.length?"体检完成，有 "+fail.length+" 项需检查":"体检通过。");if(fail.length)showError("体检发现问题",fail.map(c=>c.name+"："+c.detail).join("；"));else hideError()}catch(error){showError("体检失败",error.message)}});
$("#refresh-sessions-button").addEventListener("click",()=>refreshPeers("recent"));
let probePollTimer=null;
function renderProbe(data){const nl=String.fromCharCode(10),nl2=nl+nl,summary=data.summary||{},probes=data.probes||[],connected=Number(summary.connected||0),pending=Number(summary.pending||0),failed=Number(summary.failed||0);const tag=$("#probe-tag");if(connected){tag.className="tag green";tag.textContent="已连通"}else if(pending){tag.className="tag neutral";tag.textContent="等待回复"}else{tag.className="tag red";tag.textContent="失败"}const lines=["probe_id："+(data.probe_id||""),"总计 "+Number(summary.total||probes.length)+" · 已回复 "+connected+" · 等待 "+pending+" · 失败 "+failed];probes.forEach(item=>lines.push((item.to||"target")+" → "+item.status+(item.last_error?" · "+item.last_error:"")));lines.push(connected?"已收到关联回复，连通成立。":"投递不等于连通；目前还没有收到关联回复。");$("#probe-preview").textContent=lines.join(nl)}
function stopProbePoll(){if(probePollTimer){clearInterval(probePollTimer);probePollTimer=null}}
async function pollProbe(messageIds,probeId,attempt=0){const ids=messageIds.map(encodeURIComponent).join(",");try{const data=await api("/api/messages/probe?ids="+ids);data.probe_id=probeId;renderProbe(data);if((data.summary||{}).pending&&attempt<12){probePollTimer=setTimeout(()=>pollProbe(messageIds,probeId,attempt+1),2500)}else{probePollTimer=null;if((data.summary||{}).connected)toast("已收到关联回复，会话连通。")}}catch(error){probePollTimer=null;showError("读取连通状态失败",error.message)}}
$("#probe-button").addEventListener("click",async()=>{const sender=$("#probe-sender").value,target=$("#probe-target").value;if(!sender||!target){showError("无法测试连通","请先确保至少有两个在线会话。");return}stopProbePoll();$("#probe-tag").className="tag neutral";$("#probe-tag").textContent="检测中";$("#probe-preview").textContent="已发送只读 PROBE，等待关联回复…";try{const data=await api("/api/messages/probe",{method:"POST",body:JSON.stringify({sender,targets:[target]})});renderProbe(data);const ids=(data.probes||[]).map(item=>item.message_id).filter(Boolean);if(ids.length&&(data.summary||{}).pending)pollProbe(ids,data.probe_id||"",1)}catch(error){$("#probe-tag").className="tag red";$("#probe-tag").textContent="失败";$("#probe-preview").textContent="连通测试失败："+error.message;showError("会话连通失败",error.message)}});
function openTester(id="",endpoint="",model="",kind="api",format="chat"){kind=kind||"api";$("#test-kind").value=kind;$("#test-id").value=id||"";$("#test-endpoint").value=endpoint||"";$("#test-model").value=model||"";$("#test-format").value=format||"chat";syncSelects();$("#test-key").value="";$("#test-format-field").style.display=kind==="api"?"":"none";$("#test-key-field").style.display=kind==="api"?"":"none";$("#test-chat-button").textContent=kind==="api"?"测试完整对话":"重新检测";$("#tester-title").textContent=kind==="api"?"测试 API":kind==="local"?"测试本地模型":"测试网页模型";$("#test-result").className="result";updateTestSummary();$("#tester-modal").classList.add("show")}
function openProviderEditor(kind,item={}){$("#p-kind").value=kind;$("#p-id").value=item.id||"";$("#p-id").readOnly=!!item.id;$("#p-name").value=item.name||"";$("#p-endpoint").value=item.endpoint||item.base_url||item.url||"";$("#p-model").value=item.model||"";$("#p-format").value=item.format||"chat";syncSelects();$("#p-key").value="";$("#p-url").value=item.url||item.base_url||"";$("#p-enabled").checked=item.enabled!==false;$("#delete-provider-button").style.display=item.id?"inline-flex":"none";$("#p-endpoint-field").style.display=kind==="web"?"none":"";$("#p-model-field").style.display=kind==="api"?"":"none";$("#p-format-field").style.display=kind==="api"?"":"none";$("#p-key-field").style.display=kind==="api"?"":"none";$("#p-url-field").style.display=kind==="web"?"":"none";$("#provider-title").textContent=(item.id?"编辑 ":"新增 ")+(kind==="api"?"API":kind==="local"?"本地":"网页")+" Provider";$("#provider-modal").classList.add("show")}
function closeProviderEditor(){$("#provider-modal").classList.remove("show")}
async function saveProvider(){const kind=$("#p-kind").value;const id=$("#p-id").value.trim();const provider={name:$("#p-name").value.trim()||id,enabled:$("#p-enabled").checked};if(kind==="web")provider.url=$("#p-url").value.trim();else{provider.endpoint=$("#p-endpoint").value.trim()}if(kind!=="web")provider.model=$("#p-model").value.trim();if(kind==="api"){provider.format=$("#p-format").value;const key=$("#p-key").value.trim();if(key)provider.api_key=key}if(!id){showError("保存失败","Provider 别名不能为空");return}const button=$("#save-provider-button");button.disabled=true;try{const data=await api("/api/providers",{method:"POST",body:JSON.stringify({kind,provider:{...provider,id}})});state=data.config;savedState=data.config;closeProviderEditor();render();toast("Provider 已保存。")}catch(error){showError("保存 Provider 失败",error.message);toast(error.message,"error")}finally{button.disabled=false}}
async function deleteProvider(){const id=$("#p-id").value;if(!id||!confirm("删除 Provider "+id+"？已保存的配置会立即更新。"))return;try{const data=await api("/api/providers/delete",{method:"POST",body:JSON.stringify({kind:$("#p-kind").value,id})});state=data.config;savedState=data.config;closeProviderEditor();render();toast("Provider 已删除。")}catch(error){showError("删除 Provider 失败",error.message);toast(error.message,"error")}}
function closeTester(){$("#tester-modal").classList.remove("show")}
function toggleKey(button){const input=$("#test-key");const reveal=input.type==="password";input.type=reveal?"text":"password";button.textContent=reveal?"◉":"◎"}
function updateTestSummary(){const e=$("#test-endpoint").value.trim()||"未填写地址";const m=$("#test-model").value.trim()||"未填写模型";const k=$("#test-key").value.trim()?"本次填写的新密钥":"使用已保存密钥";$("#test-summary").textContent=e+" · "+m+" · "+k}
["#test-id","#test-endpoint","#test-model","#test-key"].forEach(s=>$(s).addEventListener("input",updateTestSummary));
async function runApiTest(mode){const result=$("#test-result");result.className="result show";$("#test-result-title").innerHTML='<span class="spinner" style="display:inline-block;vertical-align:-2px;margin-right:7px"></span>执行中';$("#test-result-meta").textContent="";$("#test-result-body").textContent="正在使用当前表单参数请求 Provider。测试期间不会保存配置，也不会输出密钥。";try{const data=await api("/api/test",{method:"POST",body:JSON.stringify({kind:$("#test-kind").value||"api",mode,id:$("#test-id").value.trim(),endpoint:$("#test-endpoint").value.trim(),model:$("#test-model").value.trim(),api_key:$("#test-key").value.trim(),format:$("#test-format").value})});result.className="result show "+(data.ok?"ok":"fail");$("#test-result-title").textContent=data.ok?"测试通过":"测试失败";$("#test-result-meta").textContent=data.elapsed_ms?(data.elapsed_ms+" ms"):"";$("#test-result-body").textContent=data.detail||data.message||"无详情";toast(data.ok?"测试通过。":"测试失败，详情已保留。",data.ok?"success":"error")}catch(error){result.className="result show fail";$("#test-result-title").textContent="测试失败";$("#test-result-meta").textContent="";$("#test-result-body").textContent=error.message;toast(error.message,"error")}}
$("#open-tester-button").addEventListener("click",()=>{const item=(state.api_providers||[])[0]||{};openTester(item.id||"",item.endpoint||"",item.model||"","api",item.format||"chat")});
$("#tester-modal").addEventListener("click",e=>{if(e.target===$("#tester-modal"))closeTester()});document.addEventListener("keydown",e=>{if(e.key==="Escape"&&$("#tester-modal").classList.contains("show"))closeTester()});
$("#provider-modal").addEventListener("click",e=>{if(e.target===$("#provider-modal"))closeProviderEditor()});document.addEventListener("keydown",e=>{if(e.key==="Escape"&&$("#provider-modal").classList.contains("show"))closeProviderEditor()});
function startCountdown(){clearInterval(refreshTimer);countdown=10;$("#refresh-count")&&($("#refresh-count").textContent=countdown);refreshTimer=setInterval(()=>{countdown--;if(countdown<=0){countdown=10;refreshPeers("recent")}$("#refresh-count")&&($("#refresh-count").textContent=countdown)},1000)}
$("#close-button").addEventListener("click",async()=>{if(dirty&&!confirm("还有未保存的修改。仍要关闭吗？"))return;const overlay=$("#close-overlay");overlay.classList.add("show");try{await api("/api/close",{method:"POST"});[1,2,3].forEach((step,i)=>setTimeout(()=>{const n=$("#close-step-"+step);if(!n)return;n.classList.remove("active");n.classList.add("done");n.querySelector(".step-mark").textContent="✓";if($("#close-step-"+(step+1)))$("#close-step-"+(step+1)).classList.add("active")},450*(i+1)));setTimeout(()=>{overlay.classList.remove("show");go("closed");toast("本地配置服务已关闭。")},1800)}catch(error){overlay.classList.remove("show");showError("关闭失败",error.message)}});
setupSelects();render();if(state.wizard_enabled)openWizard(0);startCountdown();refreshPeers("recent").then(ok=>{if(ok)setTimeout(()=>{refreshConfig(false);syncSelects()},150)});
async function refreshExtMemory(){
  try{
    const st=await api("/api/external-memory/status");
    const tag=$("#ext-mem-tag"),desc=$("#ext-mem-desc"),act=$("#ext-mem-actions");
    if(!tag||!desc||!act)return;
    if(!st.installed){
      tag.className="tag neutral";tag.textContent="未安装";
      desc.textContent=st.available?`已检测到本地外装 Skill（${st.repo_dir}），安装后下次启动将出现选项 3 独立配置入口。`:"未检测到本地 adaptive-voice 仓库，可设置 ADAPTIVE_MEMORY_REPO 后安装。";
      act.innerHTML=st.available?'<button class="btn primary" type="button" onclick="execExtMemoryAction(\\'install\\')">安装外装记忆系统</button>':'';
      return;
    }
    tag.className=st.write_enabled?"tag green":"tag amber";
    tag.textContent=st.write_enabled?"已安装 · 正常读写":"已安装 · 只读（已停写）";
    desc.textContent=`独立存储目录：${st.storage_dir} · 已接入：${(st.targets||[]).join(", ")||"默认"}`;
    act.innerHTML=[
      '<button class="btn primary" type="button" onclick="execExtMemoryAction(\\'open_web\\')">打开独立记忆与肖像工作台（选项 3）</button>',
      st.write_enabled?'<button class="btn" type="button" onclick="execExtMemoryAction(\\'pause_write\\')">关闭写入（仅保留只读）</button>':'<button class="btn" type="button" onclick="execExtMemoryAction(\\'install\\')">恢复写入权限</button>',
      '<button class="btn danger" type="button" onclick="$(\\'#ext-mem-remove-modal\\').classList.add(\\'show\\')">移除外装 Skill…</button>'
    ].join("");
  }catch(e){}
}
async function execExtMemoryAction(action,extra={}){
  try{
    const res=await api("/api/external-memory/action",{method:"POST",body:JSON.stringify({action,...extra})});
    $("#ext-mem-remove-modal")&&$("#ext-mem-remove-modal").classList.remove("show");
    toast(res.message||(res.ok?"操作已完成":"操作未完成"));
    await refreshExtMemory();
  }catch(e){showError("外装记忆操作失败",e.message)}
}
function confirmPurgeExtMemory(){
  if(!confirm("高危确认：确定要彻底根除外装记忆 Skill 并永久删除全部本地记忆数据吗？此操作不可撤销！"))return;
  execExtMemoryAction("remove",{keep_read:false,purge_all:true});
}
let extMemEmbedLoaded=false;
async function ensureExtMemoryEmbed(){
  if(extMemEmbedLoaded)return;
  const frame=$("#ext-mem-iframe"),loading=$("#ext-mem-embed-loading");
  if(!frame||!loading)return;
  try{
    const res=await api("/api/external-memory/embed");
    if(res.available&&res.embed_url){
      frame.src=res.embed_url;
      frame.style.display="block";
      loading.style.display="none";
      extMemEmbedLoaded=true;
    }else{
      loading.innerHTML='<div class="empty-state">尚未检测到外装 adaptive-voice 仓库，请将其放到本机目录或设置环境变量 ADAPTIVE_MEMORY_REPO 后刷新。</div>';
    }
  }catch(e){
    loading.innerHTML=`<div class="empty-state">加载外装记忆工作台失败：${esc(e.message)}</div>`;
  }
}
$$("[data-goto='memory']").forEach(btn=>btn.addEventListener("click",()=>ensureExtMemoryEmbed()));
refreshExtMemory();
</script>
</body>
</html>"""
    replacements = {
        "__NAV__": nav_html,
        "__SNAPSHOT__": _json_for_script(snapshot),
        "__ONLINE__": str(len(online)),
        "__PROVIDERS__": str(model_count),
        "__API_ROWS__": api_rows,
        "__LOCAL_ROWS__": local_rows,
        "__WEB_ROWS__": web_rows,
        "__PEER_ROWS__": peer_rows,
        "__FUSION_BADGE__": fusion_badge,
        "__FUSION_TAG__": fusion_tag,
        "__FUSION_REASON__": _text(fusion_reason),
        "__MODE_CLASS__": "existing" if mode["badge"] == "现有配置" else "first-run",
        "__MODE_TITLE__": _text(mode["title"]),
        "__MODE_DETAIL__": _text(mode["detail"]),
        "__MODE_SUMMARY__": _text(mode_summary),
        "__MODE_BADGE__": _text(mode["badge"]),
        "__MODE_TAG__": mode["tag"],
        "__COMMANDER_BADGE__": "已开启" if (config.get("commander") or {}).get("enabled") else "已关闭",
        "__COMMANDER_TAG__": "green" if (config.get("commander") or {}).get("enabled") else "neutral",
        "__COMMANDER_REASON__": _text("允许主流程请求审查" if (config.get("commander") or {}).get("enabled") else "未启用"),
    }
    for marker, value in replacements.items():
        page = page.replace(marker, value)
    return page
