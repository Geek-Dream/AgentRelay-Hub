"""一次性本地配置中心的静态页面。"""
from __future__ import annotations

import json
from typing import Any

try:
    from . import config_web_components
except ImportError:
    import config_web_components


def _replace_once(page: str, needle: str, replacement: str) -> str:
    if page.count(needle) != 1:
        raise RuntimeError(f"配置页模板锚点不唯一：{needle[:80]}")
    return page.replace(needle, replacement, 1)


def _apply_voice_ui(page: str) -> str:
    """Add the shared output-style switcher without introducing another store."""
    view = r"""<div id="voice" class="view"><div class="head"><div><h1>输出风格</h1><p class="hint">只改变 Agent 的表达方式，不改变事实、结论、技术判断或安全审批。这里的设置与命令、自然语言、Hook 共用同一份本地配置。</p></div><button class="btn primary" onclick="saveVoice()">保存模式</button></div><div class="card"><div class="form"><div class="field full"><label>默认输出风格</label><select id="voice-mode"><option value="normal">正常 · 不额外调整表达</option><option value="eli5">5岁能懂 · 大白话 + 生活例子 + 术语解释</option><option value="expert">专业 · 准确术语 + 技术细节 + Agent 沟通</option><option value="adaptive">个性化 · 按明确同意保存的画像适应</option></select><p class="hint">保存后对后续对话生效；单次对话中的明确风格要求优先。</p></div></div><div class="form"><div class="field full"><h2>明确同意的画像</h2><p class="hint">只记录你填写的表达偏好；不从年龄、职业推断能力或性格。学习更新必须重新审查和同意，可撤销上一次更新。</p></div><input id="v-profession" placeholder="职业（可选）"><input id="v-age" placeholder="年龄（可选）"><input id="v-address" placeholder="称呼（可选）"><input id="v-personality" placeholder="性格偏好（可选）"><input id="v-style" placeholder="表达风格（可选）"><input id="v-prompt" placeholder="额外提示词（可选）"><div class="field full"><div class="switch-row"><div><label>我明确同意保存 / 学习更新画像</label><small>不勾选只保存模式，不保存画像；可随时撤销。</small></div><label class="switch"><input id="voice-profile-consent" type="checkbox"><span class="slider"></span></label></div><div id="voice-profile-tags" class="wizard-profile-tags"></div><div class="toolbar"><button class="btn primary" onclick="saveVoiceProfile()">保存 / 学习更新</button><button class="btn danger" onclick="restoreVoiceProfile()">撤销上一次更新</button></div></div></div><div class="notice">会话内切换：<code>/adaptive-voice eli5</code>、<code>/adaptive-voice expert</code>、<code>/adaptive-voice adaptive</code>、<code>/adaptive-voice normal</code>。<br><strong>画像不等于模式：</strong>只有明确同意后，才会保存画像；不同 Agent 可在 skill 的 profiles/agents/&lt;agent-id&gt;.md 覆盖默认风格。</div><pre id="voice-profile-review" class="check-result"></pre></div></div>"""
    javascript = r"""
function renderVoice(){if(!$('voice-mode'))return;const voice=state.voice||{};$('voice-mode').value=voice.mode||'normal';const profile=state.voice_profile||{};$('voice-profile-review').textContent=profile.content||'尚未保存画像';$('voice-profile-tags').innerHTML=(profile.tags||[]).map(tag=>`<span class="stag on">${esc(tag)}</span>`).join('')}
function fillVoiceProfile(){const profile=state.voice_profile||{};const labels={profession:'职业',age:'年龄',address:'称呼',personality:'性格偏好',style:'表达风格',prompt:'额外提示词'};Object.entries(labels).forEach(([key,label])=>{const match=(profile.content||'').match(new RegExp('## '+label+'\\n([^\\n]*)'));$('v-'+key).value=match?match[1]:''})}
function voiceProfileFields(){const result={};['profession','age','address','personality','style','prompt'].forEach(key=>result[key]=$('v-'+key).value.trim());return result}
async function saveVoiceProfile(){if(!$('voice-profile-consent').checked){toast('请先明确同意保存或更新画像');return}try{const previous=(state.voice_profile||{}).content||'';const data=await api((state.voice_profile||{}).saved?'/api/voice-profile/revise':'/api/voice-profile/save',{method:'POST',body:JSON.stringify({...voiceProfileFields(),consent:true,base_content:previous})});window.voiceProfileUndo=previous;Object.assign(state,data.config);renderVoice();toast('画像已按明确同意保存；可撤销上一次更新')}catch(error){toast(error.message)}}
async function restoreVoiceProfile(){if(typeof window.voiceProfileUndo!=='string'){toast('本次页面没有可撤销的画像更新');return}if(!$('voice-profile-consent').checked){toast('撤销画像也需要明确同意');return}try{const data=await api('/api/voice-profile/restore',{method:'POST',body:JSON.stringify({content:window.voiceProfileUndo,consent:true})});delete window.voiceProfileUndo;Object.assign(state,data.config);renderVoice();toast('已撤销上一次画像更新')}catch(error){toast(error.message)}}
async function saveVoice(){const button=event&&event.currentTarget;await withBusy(button,async()=>{try{const data=await api('/api/settings',{method:'POST',body:JSON.stringify({voice:{mode:$('voice-mode').value}})});Object.assign(state,data.config);renderVoice();toast('输出风格已保存，后续对话生效')}catch(error){toast(error.message)}},'保存中…');}
"""
    page = _replace_once(
        page, '<span>Commander</span></button>',
        '<span>Commander</span></button><button data-tab="voice"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M21 15a4 4 0 0 1-4 4H8l-5 3V7a4 4 0 0 1 4-4h10a4 4 0 0 1 4 4z"/><path d="M8 9h8M8 13h5"/></svg><span>输出风格</span></button>',
    )
    page = _replace_once(page, '<div id="security" class="view">', view + '<div id="security" class="view">')
    page = _replace_once(page, "renderFusion();renderTargets();stagger()", "renderFusion();renderVoice();renderTargets();stagger()")
    page = _replace_once(page, "initTheme();render();", "initTheme();render();fillVoiceProfile();")
    page = _replace_once(
        page,
        '<div class="field full"><label>Commander 终端程序</label>',
        '<div class="field full"><div class="switch-row"><div><label>主审查桌面通知</label><small>默认关闭。一次主审查开始、结束各通知一次，子 Agent 和轮询不通知。</small></div><label class="switch"><input id="commander-review-notifications" type="checkbox"><span class="slider"></span></label></div></div><div class="field full"><label>Commander 终端程序</label>',
    )
    page = _replace_once(
        page,
        "if($('notifications-enabled'))$('notifications-enabled').checked=notificationsOn;",
        "if($('notifications-enabled'))$('notifications-enabled').checked=notificationsOn;if($('commander-review-notifications'))$('commander-review-notifications').checked=(state.notifications||{}).review_enabled===true;",
    )
    page = _replace_once(
        page,
        "notifications:{enabled:$('notifications-enabled').checked}",
        "notifications:{enabled:$('notifications-enabled').checked,review_enabled:$('commander-review-notifications').checked}",
    )
    return _replace_once(page, "async function saveCommander()", javascript + "\nasync function saveCommander()")


def _apply_fusion_ui(page: str) -> str:
    css = r"""
.fusion-status{display:flex;align-items:flex-start;gap:10px;margin-top:16px;padding:12px 14px;border:1px solid var(--line);border-radius:8px;background:#f7f9fa}.fusion-status .dot{margin-top:6px}.fusion-status strong{display:block;font-size:14px}.fusion-status small{display:block;color:var(--muted);margin-top:2px}.fusion-status.ready{border-color:#bfe8d8;background:#effaf5}.fusion-status.warn{border-color:#efd39e;background:#fff8e9}.fusion-status.off{background:#f5f7f8}.fusion-overview{display:flex;align-items:center;justify-content:space-between;gap:14px;margin-top:14px;margin-bottom:20px;padding:12px 14px;border:1px solid #efd39e;border-radius:8px;background:#fff8e9}.fusion-overview.ready{border-color:#bfe8d8;background:#effaf5}.fusion-overview strong{display:block}.fusion-overview small{display:block;color:var(--muted);margin-top:2px}.fusion-command{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:14px;padding:11px 12px;border:1px solid var(--line);border-radius:8px;background:#f7f9fa;font-size:13px}.fusion-command code{padding:2px 6px;border-radius:5px;background:#e8eef2;color:#34495e}@media(max-width:780px){.fusion-overview,.fusion-command{align-items:flex-start;flex-direction:column}}
.web-vision-status{margin-top:10px;padding:10px 12px;border-left:3px solid var(--line-strong);background:var(--panel-soft);font-size:12px}.web-vision-status.ready{border-left-color:var(--teal)}.web-vision-status strong,.web-vision-status small{display:block}.web-vision-status small{margin-top:3px;color:var(--muted);line-height:1.6}
"""
    nav = r"""<button data-tab="fusion"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><circle cx="6" cy="12" r="3"/><circle cx="18" cy="6" r="3"/><circle cx="18" cy="18" r="3"/><path d="m8.6 10.5 6.8-3M8.6 13.5l6.8 3"/></svg><span>Fusion 辅助 Agent</span></button>"""
    overview = r"""<div id="fusion-overview" class="fusion-overview"></div><div class="grid" id="stats"></div>"""
    view = r"""<div id="fusion" class="view"><div class="head"><div><h1>Fusion 辅助 Agent</h1><p class="hint">主 Agent 负责拆解任务、审查改动和最终验收；Fusion 只承接明确的辅助调查、批量阅读和局部杂活。</p></div><button class="btn primary" onclick="saveFusion()">保存</button></div><div class="card"><div class="form"><div class="field full"><div class="switch-row"><div><label>启用 Fusion 辅助能力</label><small>Provider 留空时自动按 API → 本地选择，不会继承网页默认模型。</small></div><label class="switch"><input id="fusion-enabled" type="checkbox"><span class="slider"></span></label></div></div><div class="field full"><div class="switch-row"><div><label>Beta 网页测试协助</label><small>默认关闭。显式开启后，网页外援、Hook 和网页识图才可作为最后辅助；网页不能执行本机任务。</small></div><label class="switch"><input id="web-assist-enabled" type="checkbox" onchange="updateWebAssistControls()"><span class="slider"></span></label></div></div><div class="field full"><label>Provider</label><select id="fusion-provider" onchange="updateFusionControls(true)"></select><p class="hint" id="fusion-provider-note">留空自动使用 API → 本地；也可精确指定 Provider。</p></div><div class="field"><label>工具模式</label><select id="fusion-mode" onchange="updateFusionControls(true)"><option value="readonly">只读：查阅、搜索和整理</option><option id="fusion-coding-option" value="coding">可修改：写入文件并执行命令</option></select><p class="hint" id="fusion-mode-note">只读模式不能写文件或执行命令。</p></div></div><div id="fusion-status" class="fusion-status"></div><div class="notice">正常协助只使用 API 或本地模型。Beta 网页测试协助是可选尾巴功能，不参与默认路由，也不能获得本机文件写入和 shell 能力。</div><div class="fusion-command"><span>会话内也可管理同一份配置</span><code>/agent-fusion</code></div></div></div>"""
    view = _replace_once(
        view,
        '<div class="field full"><label>Provider</label>',
        '<div class="field full"><div id="web-vision-status" class="web-vision-status" role="status"></div></div>'
        '<div class="field full"><label>Provider</label>',
    )
    javascript = r"""
function fusionReason(reason){
  const messages={
    READY:['Fusion 可用','主 Agent 可以按需分配辅助调查、批量阅读或已确认的局部修改。'],
    FUSION_DISABLED:['Fusion 已关闭','保存为开启后才会接受主 Agent 的委派。'],
    FUSION_PROVIDER_NOT_CONFIGURED:['没有可用的执行模型','请配置 API 或本地模型；只有开启 Beta 后，网页才可作为最后辅助。'],
    WEB_ASSIST_BETA_DISABLED:['Beta 网页测试协助未开启','网页 Provider 已被阻止，不会检查登录或启动浏览器；请改选 API/本地，或显式开启 Beta。'],
    FUSION_PROVIDER_NOT_FOUND:['已配置的 Provider 不存在','原 Provider 可能已被删除；请重新选择。'],
    FUSION_PROVIDER_DISABLED:['已配置的 Provider 已停用','请先启用该 Provider，或在这里重新选择。'],
    FUSION_PROVIDER_NOT_READY:['Provider 配置不完整','缺少必要地址或模型名称，当前不可调用。'],
    FUSION_TOOL_MODE_UNSUPPORTED:['当前工具模式不受支持','网页 Provider 只能使用 readonly；请切换模式或改选 local/api。'],
    FUSION_PROVIDER_AMBIGUOUS:['Provider 引用不唯一','请选择带 web/local/api 前缀的完整引用。'],
    COMMANDER_ACTIVE:['Commander 正在运行','Fusion 会自动让位，Commander 结束后恢复本地可委派状态。'],
    COMMANDER_CHILD:['当前是 Commander 子会话','这里不能调用 Fusion。'],
    FUSION_CHILD:['当前是 Fusion 子会话','Fusion 不会递归调用自身。']
  };
  return messages[reason]||['Fusion 暂不可用',reason||'尚未完成配置'];
}
function fusionProviderOptions(selected){
  const groups=[['API 模型','api'],['本地模型','local'],['Beta 网页模型（最后辅助）','web']];
  const webEnabled=$('web-assist-enabled').checked;
  let known=false;
  let html=`<option value="">自动：API → 本地${webEnabled?' → Beta 网页':''}</option>`;
  groups.forEach(([label,kind])=>{
    const items=providers(kind);
    if(!items.length)return;
    html+=`<optgroup label="${label}">`;
    items.forEach(p=>{
      const ref=kind+':'+p.id;
      if(ref===selected)known=true;
      const unavailable=p.enabled===false||(kind==='web'&&!webEnabled);
      const disabled=unavailable?' disabled':'';
      const state=p.enabled===false?'（已停用）':(kind==='web'&&!webEnabled?'（Beta 已关闭）':'');
      html+=`<option value="${esc(ref)}"${disabled}>${esc(p.name||p.id)} · ${esc(ref)}${state}</option>`;
    });
    html+='</optgroup>';
  });
  if(selected&&!known)html+=`<option value="${esc(selected)}" selected>配置失效 · ${esc(selected)}</option>`;
  return html;
}
function updateFusionControls(announce=false){
  const provider=$('fusion-provider').value;
  const mode=$('fusion-mode');
  const coding=$('fusion-coding-option');
  const isWeb=provider.startsWith('web:');
  const webEnabled=$('web-assist-enabled').checked;
  coding.disabled=isWeb;
  if(isWeb&&mode.value==='coding'){
    mode.value='readonly';
    if(announce)toast('网页 Provider 只能使用只读模式，已切换为 readonly');
  }
  $('fusion-provider-note').textContent=isWeb&&!webEnabled?'该网页 Provider 已保留，但调用会被阻止；开启 Beta 或改选 API/本地。':'留空自动使用 API → 本地；也可精确指定 Provider。';
  $('fusion-mode-note').textContent=isWeb?'网页 Provider 不具备工具协议，只能只读协作。':(mode.value==='coding'?'可修改模式允许 Fusion 写入工作区并执行命令。':'只读模式不能写文件或执行命令。');
}
function updateWebAssistControls(){
  const provider=$('fusion-provider');
  const selected=provider.value;
  provider.innerHTML=fusionProviderOptions(selected);
  provider.value=selected;
  updateFusionControls(false);
  renderWebVisionStatus();
}
function webVisionModes(p){
  const images=(p.conversation||{}).images||{};
  const names={flash:'极速',expert:'专家',hybrid:'混合'};
  return ['flash','expert','hybrid'].filter(mode=>images[mode]===true).map(mode=>names[mode]);
}
function visionLabel(p){return p.vision===true?' · 已声明视觉':' · 未声明视觉'}
function renderWebVisionStatus(){
  const node=$('web-vision-status');
  if(!node)return;
  const beta=$('web-assist-enabled').checked;
  const entries=providers('web').filter(p=>p.enabled!==false);
  const capable=entries.filter(p=>webVisionModes(p).length>0);
  let title='';
  let detail='';
  if(!entries.length){
    title='未配置网页视觉';
    detail='主动识图只使用本地视觉；没有本地视觉时使用 API 视觉。';
  }else if(!capable.length){
    title='网页 Provider 未声明视觉';
    detail='请在“线上模型”编辑页按会话勾选支持图片；当前不会把图片发送给网页。';
  }else{
    const models=capable.map(p=>`${p.name||p.id}（${webVisionModes(p).join('、')}）`).join('；');
    title=beta?'网页视觉可作为最后辅助':'网页视觉已声明，Beta 当前关闭';
    detail=models+(beta?'。仅用户主动调用 agent-image 时，排在本地/API 主路由之后。':'。不会检查网页登录或启动浏览器。');
  }
  node.className='web-vision-status '+(beta&&capable.length?'ready':'off');
  node.innerHTML=`<strong>${esc(title)}</strong><small>${esc(detail)}</small>`;
}
function renderFusion(){
  const fusion=state.fusion||{};
  const fusionState=state.fusion_state||{};
  const enabled=fusion.enabled!==false;
  const webEnabled=(state.web_assist||{}).enabled===true;
  const selected=String(fusion.provider_id||'');
  const reason=fusionState.reason||(enabled?(selected?'FUSION_PROVIDER_NOT_READY':'FUSION_PROVIDER_NOT_CONFIGURED'):'FUSION_DISABLED');
  const ready=!!fusionState.delegable;
  const [title,detail]=fusionReason(reason);
  $('fusion-enabled').checked=enabled;
  $('web-assist-enabled').checked=webEnabled;
  $('fusion-provider').innerHTML=fusionProviderOptions(selected);
  $('fusion-provider').value=selected;
  $('fusion-mode').value=fusion.tool_mode||'readonly';
  updateFusionControls(false);
  renderWebVisionStatus();
  const status=$('fusion-status');
  status.className='fusion-status '+(ready?'ready':(enabled?'warn':'off'));
  status.innerHTML=`<span class="dot ${ready?'on':'off'}"></span><div><strong>${esc(title)}</strong><small>${esc(detail)}</small></div>`;
  const overview=$('fusion-overview');
  overview.className='fusion-overview '+(ready?'ready':'');
  overview.innerHTML=`<div><strong>Fusion · ${esc(title)}</strong><small>${esc(detail)}</small></div>${ready?'<span class="stag on">可委派</span>':'<button class="btn" onclick="showFusionTab()">配置 Fusion</button>'}`;
}
function showFusionTab(){const button=document.querySelector('.nav [data-tab="fusion"]');if(button)button.click()}
async function saveFusion(){
  const button=event&&event.currentTarget;
  await withBusy(button,async()=>{
  try{
    const toolMode=$('fusion-mode').value;
    const currentMode=(state.fusion||{}).tool_mode||'readonly';
    const enteringCoding=toolMode==='coding'&&currentMode!=='coding';
    if(enteringCoding&&!confirm('允许 Fusion 修改工作区文件并执行 shell 命令？主 Agent 仍会审查并重新验证结果。'))return;
    const data=await api('/api/settings',{method:'POST',body:JSON.stringify({web_assist:{enabled:$('web-assist-enabled').checked},fusion:{enabled:$('fusion-enabled').checked,provider_id:$('fusion-provider').value,tool_mode:toolMode,confirm_coding:enteringCoding}})});
    Object.assign(state,data.config);
    render();
    toast('Fusion 配置已保存');
  }catch(error){toast(error.message)}
  },'保存中…');
}
"""
    page = _replace_once(page, "</head>", f"<style>{css}</style></head>")
    page = _replace_once(
        page,
        '<span>Commander</span></button>',
        '<span>Commander</span></button>' + nav + _COLLAB_NAV,
    )
    page = _replace_once(
        page,
        '<div class="grid" id="stats"></div>',
        overview,
    )
    page = _replace_once(
        page,
        '<div id="security" class="view">',
        view + _COLLAB_VIEW + '<div id="security" class="view">',
    )
    page = _replace_once(
        page,
        '<div class="stack" id="web-list"></div>',
        '<div class="notice">网页协助默认不参与任务，只是可选的 Beta 最后辅助。'
        '<button class="btn" onclick="showFusionTab()">管理 Beta 开关</button></div>'
        '<div class="stack" id="web-list"></div>',
    )
    page = _replace_once(
        page,
        "renderTargets();stagger()",
        "renderFusion();renderTargets();stagger()",
    )
    page = _replace_once(
        page,
        "async function saveCommander()",
        javascript + "\n" + _COLLAB_JS + "\nasync function saveCommander()",
    )
    page = _replace_once(
        page,
        "const pics=(c.images&&Object.keys(c.images).some(k=>c.images[k]))?' · 可识图':'';",
        "const pics=(c.images&&Object.keys(c.images).some(k=>c.images[k]))?' · 已声明视觉':' · 未声明视觉';",
    )
    page = _replace_once(
        page,
        "if(kind==='local')return '<b>协作模型</b>：本地执行任务按 API → 本地路由'+limit;",
        "if(kind==='local')return '<b>协作模型</b>：本地执行任务按 API → 本地路由'+visionLabel(p)+limit;",
    )
    page = _replace_once(
        page,
        "return `<b>协作模型 · 消息格式 ${fmtMap[p.format]||'Chat'}</b>${limit}`",
        "return `<b>协作模型 · 消息格式 ${fmtMap[p.format]||'Chat'}</b>${visionLabel(p)}${limit}`",
    )
    page = _replace_once(
        page,
        "${limitFields('local',p)}</div><div class=\"notice warn\">",
        "${limitFields('local',p)}<div class=\"field full\">${switchRow('f-vision','支持图片识别','只有模型和接口确实支持图片输入时才开启；有本地视觉时优先于 API',p.vision===true)}</div></div><div class=\"notice warn\">",
    )
    page = _replace_once(
        page,
        "${limitFields('api',p)}</div><div class=\"notice warn\">",
        "${limitFields('api',p)}<div class=\"field full\">${switchRow('f-vision','支持图片识别','只有视觉模型才开启；没有本地视觉模型时，AgentImage 使用此 API',p.vision===true)}</div></div><div class=\"notice warn\">",
    )
    page = _replace_once(
        page,
        "}else{p.endpoint=$('f-endpoint').value.trim();p.model=$('f-model').value.trim()}if(kind==='api')",
        "}else{p.endpoint=$('f-endpoint').value.trim();p.model=$('f-model').value.trim();p.vision=!!($('f-vision')||{}).checked}if(kind==='api')",
    )
    return page


_COLLAB_NAV = (
    '<button data-tab="collab"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true">'
    '<path d="M17 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9.5" cy="7" r="4"/>'
    '<path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>'
    '</svg><span>会话协作</span></button>'
)

_COLLAB_VIEW = r"""<div id="collab" class="view"><div class="head"><div><h1>会话协作</h1><p class="hint">把本机已接入的 Agent 会话互相连通、测通、指派任务。消息走本机消息总线；投递不等于回复，只有收到关联回复才算连通。</p></div><div class="toolbar"><button class="btn" onclick="refreshCollabPeers()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.34 5.66"/><path d="M20 4v7h-7"/></svg><span>刷新会话</span></button></div></div><div class="card"><div class="form"><div class="field"><label for="collab-scope">会话范围</label><select id="collab-scope" onchange="refreshCollabPeers()"><option value="recent">10 分钟内有心跳</option><option value="live">当前在线（5 分钟内）</option><option value="all">全部历史会话</option></select></div><div class="field"><label for="collab-sender">发起会话</label><select id="collab-sender" onchange="renderCollabPeers()"></select></div><div class="field full"><label>接收会话（1–8 个）</label><div class="message-probe-grid" id="collab-targets"></div><p class="hint" id="collab-availability"></p></div><div class="field full"><label for="collab-body">要对方做什么</label><textarea id="collab-body" rows="4" placeholder="例如：帮我看一下 scripts/config_web.py 里 select 组件的键盘处理有没有遗漏边界情况，只读检查，不要改文件。" style="width:100%;min-height:92px;border:1px solid var(--line);border-radius:7px;padding:9px 11px;background:rgba(4,10,19,.82);color:var(--ink);font:inherit;font-size:13px;resize:vertical;outline:0"></textarea></div><div class="field"><label for="collab-review">这次指派的性质</label><select id="collab-review"><option value="new">新任务</option><option value="follow_up">延续已有任务</option><option value="skip">仅通知，不要求执行</option></select></div><div class="field"><label for="collab-reason">为什么发这条（必填，供对方判断）</label><input id="collab-reason" placeholder="例如：需要独立视角复核键盘边界"></div><div class="field full" id="collab-related-field" style="display:none"><label for="collab-related-task">关联任务 ID</label><input id="collab-related-task" placeholder="延续任务时填写原 task_id"></div></div><div class="toolbar"><button class="btn primary" id="collab-send" type="button" onclick="sendCollabTask()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="m22 2-7 20-4-9-9-4z"/><path d="M22 2 11 13"/></svg><span>指派任务</span></button><button class="btn" id="collab-test" type="button" onclick="startCollabProbe()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg><span>仅测试连通</span></button></div><div id="collab-results" class="check-result" role="status" aria-live="polite"></div></div><div class="card target-panel"><p class="hint">没看到你的 Agent？它必须真的跑起来并注册过心跳才会出现在这里。装了 Skill 但没有启动会话的 Agent 不会冒充在线。</p></div></div>"""

_COLLAB_JS = r"""
let collabPeers=Array.isArray(state.message_agents)?state.message_agents:[];
function peerLabel(peer){return peer.display_name||peer.name||peer.host+' · '+peer.session_id}
function peerDetail(peer){return [peer.host,peer.workspace||'',peer.live===false?'暂无近期心跳':peer.age_seconds>60?'约 '+Math.round(peer.age_seconds/60)+' 分钟前有心跳':'近期有心跳'].filter(Boolean).join(' · ')}
function collabTargets(){
  return [...document.querySelectorAll('.collab-target:checked')].map(box=>box.value);
}
function renderCollabPeers(){
  const select=$('collab-sender');
  if(!select)return;
  const previous=select.value;
  const chosen=new Set(collabTargets());
  select.innerHTML=collabPeers.length
    ? collabPeers.map(peer=>`<option value="${esc(peer.address)}">${esc(peerLabel(peer))} · ${esc(peer.host)}</option>`).join('')
    : '<option value="">暂无在线会话</option>';
  if(collabPeers.some(peer=>peer.address===previous))select.value=previous;
  const sender=select.value;
  const recipients=collabPeers.filter(peer=>peer.address!==sender);
  $('collab-targets').innerHTML=recipients.map(peer=>{
    const detail=peerDetail(peer);
    return `<label class="message-peer-option"><input class="collab-target" type="checkbox" value="${esc(peer.address)}" ${chosen.has(peer.address)?'checked':''} ${peer.live===false?'disabled':''}><span><strong>${esc(peerLabel(peer))}</strong><small>${esc(detail)}</small></span></label>`;
  }).join('')||'<div class="empty">还需要另一个在线会话。</div>';
  const error=state.message_agents_error||'';
  $('collab-availability').textContent=error||(collabPeers.length<2
    ? '至少需要两个近期有心跳的会话；程序已安装但未注册时不会出现在这里。'
    : `发现 ${collabPeers.length} 个可协作会话。`);
  const send=$('collab-send');
  if(send)send.disabled=collabPeers.length<2;
  const test=$('collab-test');
  if(test)test.disabled=collabPeers.length<2;
  const probeSelect=$('message-probe-sender');
  if(probeSelect){
    const keep=probeSelect.value;
    probeSelect.innerHTML=select.innerHTML;
    if(collabPeers.some(peer=>peer.address===keep))probeSelect.value=keep;
  }
}
async function refreshCollabPeers(){
  const button=event&&event.currentTarget;
  await withBusy(button,async()=>{
    try{
      const data=await api('/api/messages/peers?scope='+encodeURIComponent($('collab-scope').value));
      collabPeers=Array.isArray(data.agents)?data.agents:[];
      state.message_agents=collabPeers;
      state.message_agents_error='';
      messagePeers=collabPeers;
      renderCollabPeers();
      renderMessagePeers();
    }catch(error){toast(error.message)}
  },'刷新中…');
}
async function sendCollabTask(){
  collabPeers=Array.isArray(state.message_agents)?state.message_agents:collabPeers;
  $('collab-review').onchange=()=>{$('collab-related-field').style.display=$('collab-review').value==='follow_up'?'flex':'none'};
  renderCollabPeers();
}
function renderCollab(){
  collabPeers=Array.isArray(state.message_agents)?state.message_agents:collabPeers;
  $('collab-review').onchange=()=>{$('collab-related-field').style.display=$('collab-review').value==='follow_up'?'flex':'none'};
  renderCollabPeers();
}
async function startCollabProbe(){
  $('message-probe-sender').value=$('collab-sender').value;
  renderMessagePeers();
  const selected=new Set(collabTargets());
  document.querySelectorAll('.message-probe-target').forEach(box=>{box.checked=selected.has(box.value)});
  await startMessageProbe();
}
async function sendCollabTask(){
  const sender=$('collab-sender').value;
  const targets=collabTargets();
  const body=$('collab-body').value.trim();
  const review=$('collab-review').value;
  const reason=$('collab-reason').value.trim();
  if(!sender||!targets.length||targets.length>8){toast('请选择一个发起会话和 1–8 个接收会话');return}
  if(!body){toast('请填写要对方做什么');return}
  if(!reason){toast('请填写这次指派的原因，对方要靠它判断');return}
  if(!confirm(`向 ${targets.length} 个会话指派任务？对方会收到真实消息。`))return;
  const button=$('collab-send');
  const box=$('collab-results');
  await withBusy(button,async()=>{
    box.textContent=`正在向 ${targets.length} 个会话投递…`;
    try{
      const data=await api('/api/messages/send',{method:'POST',body:JSON.stringify({sender,targets,body,review_action:review,review_reason:reason,related_task_id:$('collab-related-task').value.trim()})});
      const sent=Array.isArray(data.sent)?data.sent:[];
      const failed=Array.isArray(data.failed)?data.failed:[];
      box.innerHTML=sent.map(item=>`<div class="message-probe-result wait"><strong>已投递 · ${esc(item.to)}</strong><small>${esc(item.message_id)} · 等待对方接收与回复</small></div>`).join('')
        +(data.skipped||[]).map(item=>`<div class="message-probe-result"><strong>仅记录，未派发 · ${esc(item.to)}</strong><small>${esc(item.task_id||'')}</small></div>`).join('')
        +failed.map(item=>`<div class="message-probe-result failed"><strong>失败 · ${esc(item.to)}</strong><small>${esc(item.error||'')}</small></div>`).join('');
      toast(sent.length?`已投递 ${sent.length} 条`:'没有消息被投递');
    }catch(error){box.textContent='指派失败：'+error.message}
  },'投递中…');
}
"""


def _apply_message_probe_ui(page: str) -> str:
    css = r"""
.message-probe-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.message-peer-option{display:flex;align-items:flex-start;gap:10px;min-width:0;padding:11px 12px;border:1px solid var(--line);border-radius:6px;cursor:pointer}.message-peer-option input{flex:0 0 16px;width:16px;height:16px;min-height:16px;margin:3px 0 0;padding:0;accent-color:var(--teal)}.message-peer-option>span{flex:1 1 0;min-width:0}.message-peer-option strong,.message-peer-option small{display:block;overflow-wrap:anywhere}.message-peer-option strong{font-size:12.5px}.message-peer-option small{margin-top:3px;color:var(--muted);font-size:11px;line-height:1.5}.message-probe-result{margin-top:10px;padding:11px 12px;border-left:3px solid var(--line-strong);background:var(--surface-2);overflow-wrap:anywhere}.message-probe-result.connected{border-left-color:var(--teal)}.message-probe-result.wait{border-left-color:var(--amber)}.message-probe-result.failed{border-left-color:var(--red)}.message-probe-result strong,.message-probe-result small{display:block}.message-probe-result small{margin-top:3px;color:var(--muted);line-height:1.55}.message-probe-summary{margin-bottom:10px;font-weight:650}#message-probe-start:disabled{opacity:.48;cursor:not-allowed;transform:none;box-shadow:none}@media(max-width:640px){.message-probe-grid{grid-template-columns:1fr}}
"""
    section = r"""<section class="section-block" id="message-probe"><div class="section-head"><div><span class="section-code">SESSION BUS // CORRELATED REPLY</span><h2>Agent 会话连通检测</h2></div><p class="hint">仅显示近期有真实心跳的注册会话。已投递不等于已回复。</p></div><div class="card"><div class="form"><div class="field full"><label for="message-probe-sender">发起会话</label><select id="message-probe-sender" onchange="renderMessagePeers()"></select></div><div class="field full"><label>接收会话（1–8 个）</label><div class="message-probe-grid" id="message-probe-targets"></div><p class="hint" id="message-probe-availability"></p></div></div><div class="toolbar"><button class="btn" type="button" onclick="refreshMessagePeers()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.34 5.66"/><path d="M20 4v7h-7"/></svg><span>刷新会话</span></button><button class="btn primary" id="message-probe-start" type="button" onclick="startMessageProbe()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg><span>开始检测</span></button></div><div id="message-probe-results" class="check-result" role="status" aria-live="polite"></div></div></section>"""
    javascript = r"""
let messagePeers=Array.isArray(state.message_agents)?state.message_agents:[];
let messageProbeTimer=null;
let messageProbeDeadline=0;
let messageProbeBusy=false;
let messageProbePolling=false;
function setMessageProbeBusy(value){
  messageProbeBusy=value;
  const button=$('message-probe-start');
  if(button)button.disabled=value||messagePeers.length<2;
}
function renderMessagePeers(){
  const select=$('message-probe-sender');
  if(!select)return;
  const previousSender=select.value;
  const selected=new Set([...document.querySelectorAll('.message-probe-target:checked')].map(box=>box.value));
  select.innerHTML=messagePeers.length?messagePeers.map(peer=>`<option value="${esc(peer.address)}">${esc(peer.name||peer.address)} · ${esc(peer.host)}</option>`).join(''):'<option value="">暂无在线会话</option>';
  if(messagePeers.some(peer=>peer.address===previousSender))select.value=previousSender;
  const sender=select.value;
  const targets=$('message-probe-targets');
  const recipients=messagePeers.filter(peer=>peer.address!==sender);
  targets.innerHTML=recipients.map(peer=>{
    const detail=[peer.address,peer.workspace||''].filter(Boolean).join(' · ');
    return `<label class="message-peer-option"><input class="message-probe-target" type="checkbox" value="${esc(peer.address)}" ${selected.has(peer.address)?'checked':''}><span><strong>${esc(peer.name||peer.address)}</strong><small>${esc(detail)}</small></span></label>`;
  }).join('')||'<div class="empty">还需要另一个在线会话。</div>';
  const availability=$('message-probe-availability');
  const initialError=state.message_agents_error||'';
  availability.textContent=initialError||(messagePeers.length<2?'至少需要两个近期有心跳的会话；程序已安装但未注册时不会出现在这里。':`发现 ${messagePeers.length} 个可检测会话，检测等待上限为 20 秒。`);
  setMessageProbeBusy(messageProbeBusy);
}
async function refreshMessagePeers(){
  const button=event&&event.currentTarget;
  await withBusy(button,async()=>{
  try{
    const data=await api('/api/messages/peers');
    messagePeers=Array.isArray(data.agents)?data.agents:[];
    state.message_agents=messagePeers;
    state.message_agents_error='';
    renderMessagePeers();
  }catch(error){toast(error.message)}
  },'刷新中…');
}
function messageProbeStatus(item,timedOut){
  const labels={queued:'等待宿主接收',sending:'正在投递',dispatched:'已写入宿主入口，等待回复',delivered:'已投递，等待回复',read:'已读，等待回复',replied:'已回复，连通',failed:'失败',expired:'已过期'};
  const pending=['queued','sending','dispatched','delivered','read'].includes(item.status);
  if(timedOut&&pending)return '等待关联回复超时 · 最后状态：'+(labels[item.status]||item.status);
  return labels[item.status]||item.status||'未知状态';
}
function renderMessageProbeResults(data,timedOut=false){
  const probes=Array.isArray(data.probes)?data.probes:[];
  const connected=probes.filter(item=>item.connected===true&&item.status==='replied').length;
  const waiting=probes.some(item=>['queued','sending','dispatched','delivered','read'].includes(item.status));
  const summary=timedOut&&waiting?`${connected}/${probes.length} 个会话已回复；其余会话等待超时，未判定连通。`:`${connected}/${probes.length} 个会话已回复${waiting?'，正在等待其余关联回复…':'。'}`;
  $('message-probe-results').innerHTML=`<div class="message-probe-summary">${esc(summary)}</div>`+probes.map(item=>{
    const ok=item.connected===true&&item.status==='replied';
    const failed=['failed','expired'].includes(item.status);
    const peer=messagePeers.find(candidate=>candidate.address===item.to)||{};
    const error=item.last_error?`<small>${esc(item.last_error)}</small>`:'';
    return `<div class="message-probe-result ${ok?'connected':failed?'failed':'wait'}"><strong>${esc(peer.name||item.to)} · ${esc(messageProbeStatus(item,timedOut))}</strong><small>${esc(item.to)} · ${esc(item.message_id)}</small>${error}</div>`;
  }).join('');
}
function finishMessageProbe(){
  clearInterval(messageProbeTimer);
  messageProbeTimer=null;
  messageProbeDeadline=0;
  setMessageProbeBusy(false);
}
async function pollMessageProbe(messageIds){
  if(messageProbePolling)return;
  messageProbePolling=true;
  try{
    const data=await api('/api/messages/probe?ids='+encodeURIComponent(messageIds.join(',')));
    const timedOut=Date.now()>=messageProbeDeadline;
    renderMessageProbeResults(data,timedOut);
    const waiting=(data.probes||[]).some(item=>['queued','sending','dispatched','delivered','read'].includes(item.status));
    if(!waiting||timedOut)finishMessageProbe();
  }catch(error){
    finishMessageProbe();
    $('message-probe-results').textContent='检测状态读取失败：'+error.message;
  }finally{messageProbePolling=false}
}
async function startMessageProbe(){
  const sender=$('message-probe-sender').value;
  const targets=[...document.querySelectorAll('.message-probe-target:checked')].map(box=>box.value);
  if(!sender||targets.length<1||targets.length>8){toast('请选择一个发起会话和 1–8 个接收会话');return}
  clearInterval(messageProbeTimer);
  setMessageProbeBusy(true);
  $('message-probe-results').textContent=`正在向 ${targets.length} 个会话发送关联探测…`;
  try{
    const data=await api('/api/messages/probe',{method:'POST',body:JSON.stringify({sender,targets})});
    const messageIds=(data.probes||[]).map(item=>item.message_id);
    if(!messageIds.length)throw Error('消息总线没有返回探测 ID');
    renderMessageProbeResults(data,false);
    messageProbeDeadline=Date.now()+20000;
    const waiting=(data.probes||[]).some(item=>['queued','sending','dispatched','delivered','read'].includes(item.status));
    if(!waiting){finishMessageProbe();return}
    messageProbeTimer=setInterval(()=>pollMessageProbe(messageIds),1500);
  }catch(error){
    finishMessageProbe();
    $('message-probe-results').textContent='无法开始检测：'+error.message;
  }
}
"""
    page = _replace_once(page, "</head>", f"<style>{css}</style></head>")
    page = _replace_once(
        page,
        '<div class="card target-panel" id="targets-card"></div>',
        section + '<div class="card target-panel" id="targets-card"></div>',
    )
    page = _replace_once(
        page,
        "async function applyTargets()",
        javascript + "\nasync function applyTargets()",
    )
    return _replace_once(
        page,
        "initTheme();render();",
        "initTheme();render();renderMessagePeers();renderCollab();",
    )


def _apply_guided_install_ui(page: str) -> str:
    """Compose the seven-step installer from the same APIs used by custom setup."""
    css = r"""
.wizard-intro{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:18px}.wizard-intro strong{font-size:13px}.wizard-intro span{color:var(--muted);font-size:12px}.wizard-track{height:3px;margin:8px 0 18px;border-radius:3px;background:var(--line);overflow:hidden}.wizard-track i{display:block;height:100%;width:14.2857%;border-radius:inherit;background:var(--cyan);transition:width .2s}.wizard-steps{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:5px;margin-bottom:24px;padding:6px;border:1px solid var(--line);border-radius:10px;background:var(--panel-soft)}.wizard-steps button{display:flex;align-items:center;justify-content:center;gap:7px;min-width:0;min-height:44px;padding:8px 6px;border:1px solid transparent;border-radius:7px;background:transparent;color:var(--muted);font:inherit;font-size:12px;cursor:pointer;white-space:nowrap}.wizard-steps button:hover{color:var(--ink);background:var(--accent-soft)}.wizard-steps button.active{border-color:var(--line);color:var(--cyan-bright);background:var(--panel);box-shadow:0 1px 3px rgba(0,0,0,.08)}.wizard-steps button b{display:grid;place-items:center;width:21px;height:21px;flex:none;border:1px solid var(--line);border-radius:50%;font-size:10px;font-weight:600}.wizard-steps button.active b{border-color:var(--cyan);color:var(--cyan-bright);background:var(--accent-soft)}.wizard-step{display:none}.wizard-step.active{display:grid;gap:18px;align-content:start;animation:wizardIn .2s ease both}.wizard-step>h2{display:flex;align-items:center;gap:9px}.wizard-step h3{margin:24px 0 12px;font-size:14px}.wizard-step>.hint{max-width:760px;margin-bottom:20px}.wizard-section-label{margin:22px 0 10px;color:var(--muted);font-size:12px;font-weight:600}.wizard-primary{margin-top:20px}.wizard-progress{height:4px;margin:18px 0 0;border-radius:4px;background:var(--line);overflow:hidden}.wizard-progress i{display:block;height:100%;width:0;background:var(--teal);transition:width .25s}.wizard-checks{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.wizard-checks .skill-box:has(.wizard-skill-check:checked){border-color:rgba(63,182,139,.5);background:rgba(63,182,139,.08);box-shadow:inset 3px 0 var(--teal)}.wizard-model{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:12px;align-items:center;padding:12px;border:1px solid var(--line);border-radius:8px}.wizard-model small{display:block;color:var(--muted);overflow-wrap:anywhere}.wizard-profile-tags{display:flex;gap:6px;flex-wrap:wrap;margin:10px 0}.wizard-hook{display:flex;align-items:center;gap:14px;padding:16px}.wizard-hook-icon{display:grid;place-items:center;width:36px;height:36px;flex:none;border:1px solid var(--line);border-radius:9px;background:var(--panel);color:var(--cyan);font-size:13px;font-weight:650}.wizard-hook-copy{flex:1;min-width:0}.wizard-hook-copy strong{display:block;font-size:14px}.wizard-hook-copy small{display:block;margin-top:4px;color:var(--muted);font-size:12px;line-height:1.55}.wizard-footer{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:22px;padding-top:18px;border-top:1px solid var(--line)}.wizard-footer>span{color:var(--muted);font-size:12px}.wizard-footer .toolbar{width:auto}.wizard-step>h2,.wizard-step>h3,.wizard-step>.hint,.wizard-step>.notice,.wizard-step>.check-result,.wizard-step>.toolbar{margin:0}.wizard-step>.hint{max-width:760px}.wizard-form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}.btn:disabled{opacity:.42;cursor:not-allowed;transform:none;box-shadow:none}@keyframes wizardIn{from{opacity:0;transform:translateY(4px)}to{opacity:1;transform:none}}@media(max-width:1100px){.wizard-steps{grid-template-columns:repeat(4,minmax(0,1fr))}}@media(max-width:900px){.wizard-checks{grid-template-columns:1fr}}@media(max-width:760px){.wizard-steps{grid-template-columns:repeat(7,minmax(74px,1fr));overflow-x:auto;justify-content:start;scrollbar-width:thin}.wizard-steps button{flex-direction:column;gap:4px;min-height:58px;font-size:11px}.wizard-intro{align-items:flex-start;flex-direction:column;gap:4px}.wizard-hook{align-items:flex-start;flex-wrap:wrap;gap:12px;padding:14px}.wizard-hook-copy{min-width:calc(100% - 52px)}.wizard-hook .switch-row{width:100%;padding-left:50px}.wizard-model{grid-template-columns:1fr}.wizard-model .btn{justify-self:start}.wizard-form{grid-template-columns:1fr}.wizard-footer{align-items:flex-start;flex-direction:column}.wizard-footer .toolbar{display:flex;width:100%}.wizard-footer .btn{flex:1}}
"""
    nav = '<button data-tab="guided" class="active"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="m12 3 9 5-9 5-9-5z"/><path d="m3 12 9 5 9-5M3 16l9 5 9-5"/></svg><span>引导式安装</span></button><button data-tab="overview"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/></svg><span>自定义安装</span></button>'
    view = r"""
<div id="guided" class="view active"><div id="wizard"><div class="head"><div><h1>准备你的 Agent 工作台</h1><p class="hint">七步完成本机接入。每一步都可返回修改，也可以随时进入自定义安装。</p></div><button class="btn" data-tab="overview">自定义安装</button></div>
<div class="wizard-intro"><strong>引导式安装</strong><span id="wizard-step-label">第 1 步，共 7 步 · Hook 接入</span></div><div class="wizard-track" aria-hidden="true"><i id="wizard-track-bar"></i></div>
<div class="wizard-steps" role="group" aria-label="安装步骤"><button class="active" aria-label="第 1 步：Hook 接入" onclick="wizardGo(0)"><b>1</b><span>Hook</span></button><button aria-label="第 2 步：Skill 安装" onclick="wizardGo(1)"><b>2</b><span>Skill</span></button><button aria-label="第 3 步：模型配置" onclick="wizardGo(2)"><b>3</b><span>模型</span></button><button aria-label="第 4 步：Fusion 辅助" onclick="wizardGo(3)"><b>4</b><span>Fusion</span></button><button aria-label="第 5 步：Commander" onclick="wizardGo(4)"><b>5</b><span>审查</span></button><button aria-label="第 6 步：会话协作" onclick="wizardGo(5)"><b>6</b><span>协作</span></button><button aria-label="第 7 步：输出风格" onclick="wizardGo(6)"><b>7</b><span>风格</span></button></div>
<div class="card wizard-step active"><h2>选择要接入的 Agent</h2><p class="hint">只为你开启的宿主安装 AgentRelay。检测结果与接入状态分别展示，Pi 同样保留。</p><div id="wizard-hooks" class="stack"></div><button class="btn primary wizard-primary" onclick="applyWizardInstall()">安装 Hook 与 Skill</button><div class="wizard-progress" role="progressbar" aria-label="安装进度"><i id="wizard-progress-bar"></i></div><div id="wizard-install-status" class="check-result" aria-live="polite"></div></div>
<div class="card wizard-step"><h2>2. Skill 安装</h2><div id="wizard-install-summary" class="check-result" role="status" aria-live="polite"></div><p class="hint">AgentRelay、Agent Fusion、Agent Image 是随选中宿主安装的必需能力，不可取消。推荐项默认选中；本机已安装项默认不重装。</p><div class="notice">必需 Skill（锁定）：AgentRelay · Agent Fusion · Agent Image</div><div class="switch-row"><div><label>强制重装已安装 Skill</label><small>默认关闭，避免覆盖 cc-switch、Magpie 或本机已有 Skill。</small></div><label class="switch"><input id="wizard-force-skills" type="checkbox" onchange="wizardSkillChoices()"><span class="slider"></span></label></div><h3>推荐 Skill</h3><div id="wizard-recommended-skills" class="wizard-checks"></div><h3>本机已有 Skill</h3><div id="wizard-installed-skills" class="wizard-checks"></div><button class="btn" onclick="wizardGo(0)">返回并应用选择</button></div>
<div class="card wizard-step"><h2>3. 模型配置</h2><p class="hint">Commander 和 Fusion 使用 API 或本地模型。Web 是 Beta，大量本机工具与自动化功能不支持；旧网页登录流程保留在自定义安装。</p><div class="toolbar"><button class="btn primary" data-tab="api" data-wizard-jump="api">新增 API</button><button class="btn" data-tab="local" data-wizard-jump="local">新增本地模型</button><button class="btn" data-tab="web" data-wizard-jump="web">Web Beta</button><button class="btn" onclick="wizardImportModels()">只读发现 cc-switch / Magpie</button></div><div id="wizard-model-candidates" class="stack"></div><div id="wizard-configured-models" class="check-result"></div></div>
<div class="card wizard-step"><h2>4. Fusion 辅助 Agent</h2><p class="hint">主 Agent 负责判断和验收，Fusion 分担只读调查、批量阅读和测试；这里默认使用只读工具模式。</p><label class="switch-row"><span>启用 Fusion<small>需要可用的 API 或本地模型；不会自动开启网页 Beta。</small></span><span class="switch"><input id="wizard-fusion-enabled" type="checkbox"><span class="slider"></span></span></label><div class="field"><label>辅助 Provider（留空自动 API → 本地）</label><select id="wizard-fusion-provider"></select></div><button class="btn primary" onclick="saveWizardFusion()">保存 Fusion</button><div id="wizard-fusion-status" class="check-result"></div></div>
<div class="card wizard-step"><h2>5. Commander</h2><p class="hint">只有配置了 API 或本地模型才能启用，因为审查需要独立可调用的模型；网页模型不能替代。</p><div class="switch-row"><div><label>启用审查官</label><small id="wizard-commander-note"></small></div><label class="switch"><input id="wizard-commander-enabled" type="checkbox"><span class="slider"></span></label></div><div class="switch-row"><div><label>主审查桌面通知（默认关闭）</label><small>一次主审查被调用时通知一次，结束时通知一次；子 Agent 和轮询不通知。</small></div><label class="switch"><input id="review_notifications" type="checkbox"><span class="slider"></span></label></div><div class="wizard-form"><div class="field"><label>终端程序</label><input id="wizard-terminal" placeholder="codex"></div><div class="field"><label>最多子 Agent</label><select id="wizard-max-agents"><option>1</option><option>2</option><option>3</option><option>4</option><option>5</option></select></div></div><button class="btn primary" onclick="saveWizardCommander()">保存 Commander</button><div id="wizard-commander-status" class="check-result"></div></div>
<div class="card wizard-step"><h2>6. 会话协作</h2><p class="hint">默认只显示 10 分钟内有心跳的会话，使用宿主和工作区名称而非地址代码。可切换在线或全部历史会话，再发起、接收或指派任务。</p><div id="wizard-peer-summary" class="check-result"></div><div class="toolbar"><button class="btn" onclick="refreshCollabPeers();renderWizardPeers()">刷新会话</button><button class="btn primary" data-tab="collab">发起会话 / 指派任务</button><button class="btn" onclick="showMessageProbe()">测试会话连通</button></div></div>
<div class="card wizard-step"><h2>7. 输出风格</h2><p class="hint">切换风格不等于同意保存画像。职业、年龄、称呼、提示词、性格和表达偏好只按你填写的内容保存，不推断能力或性格。</p><div class="field"><label>默认模式</label><select id="wizard-voice-mode"><option value="normal">正常</option><option value="eli5">5岁能懂</option><option value="expert">专业</option><option value="adaptive">个性化</option></select></div><div class="wizard-form"><div class="field"><label>职业（可选）</label><input id="w-profession" placeholder="例如：后端工程师"></div><div class="field"><label>年龄（可选）</label><input id="w-age" placeholder="只用于措辞，不推断能力"></div><div class="field"><label>称呼（可选）</label><input id="w-address" placeholder="希望怎么称呼你"></div><div class="field"><label>性格偏好（可选）</label><input id="w-personality" placeholder="例如：直接、少寒暄"></div><div class="field"><label>表达风格（可选）</label><input id="w-style" placeholder="例如：先结论后理由"></div><div class="field"><label>额外提示词（可选）</label><input id="w-prompt" placeholder="其他表达要求"></div></div><label class="switch-row"><span>我明确同意保存或更新这份画像<small>不勾选只保存输出模式，不保存画像。后续学习更新会先显示内容，需再次同意并可撤销。</small></span><span class="switch"><input id="wizardProfileConsent" type="checkbox"><span class="slider"></span></span></label><div id="wizard-profile-tags" class="wizard-profile-tags"></div><div class="toolbar"><button class="btn primary" onclick="saveWizardVoice()">保存风格 / 画像</button><button class="btn" data-tab="voice">审查完整画像与撤销</button></div><div id="wizard-voice-status" class="check-result"></div></div>
<div class="wizard-footer"><span>你可以返回修改，未完成前不会自动应用后续设置。</span><div class="toolbar"><button class="btn" id="wizard-previous" onclick="wizardPrevious()">上一步</button><button class="btn primary" id="wizard-next" onclick="wizardNext()">下一步</button></div></div></div></div>
"""
    javascript = r"""
let wizardIndex=0;
function wizardGo(index){const steps=[...document.querySelectorAll('.wizard-step')];wizardIndex=Math.max(0,Math.min(steps.length-1,index));steps.forEach((step,i)=>{step.classList.toggle('active',i===wizardIndex);step.setAttribute('aria-hidden',String(i!==wizardIndex))});document.querySelectorAll('.wizard-steps button').forEach((button,i)=>{button.classList.toggle('active',i===wizardIndex);if(i===wizardIndex)button.setAttribute('aria-current','step');else button.removeAttribute('aria-current')});const labels=['Hook 接入','Skill 安装','模型配置','Fusion 辅助 Agent','Commander','会话协作','输出风格'];$('wizard-step-label').textContent=`第 ${wizardIndex+1} 步，共 7 步 · ${labels[wizardIndex]}`;$('wizard-track-bar').style.width=((wizardIndex+1)/7*100)+'%';$('wizard-previous').disabled=wizardIndex===0;$('wizard-next').textContent=wizardIndex===6?'返回第一步':'下一步';if(wizardIndex===2)renderWizardModels();if(wizardIndex===5)renderWizardPeers()}
function wizardNext(){wizardGo(wizardIndex===6?0:wizardIndex+1)}function wizardPrevious(){wizardGo(wizardIndex-1)}
function wizardSkillChoices(){const catalog=state.skill_catalog||{};const force=$('wizard-force-skills').checked;const skills=catalog.skills||[];const recommended=skills.filter(s=>s.installable!==false&&(catalog.defaults||[]).includes(s.id));const installed=skills.filter(s=>(s.installed_in||[]).length>0);const render=items=>items.map(s=>{const already=(s.installed_in||[]).length>0;const checked=force||!already;return `<label class="skill-box"><input class="wizard-skill-check" type="checkbox" value="${esc(s.id)}" ${checked?'checked':''}><span class="skill-copy"><strong>${esc(s.name)}</strong><small>${esc(s.id)}${already?' · 已安装 '+esc((s.installed_in||[]).join('、')):''}</small><span>${esc(s.description)}</span></span></label>`}).join('');$('wizard-recommended-skills').innerHTML=render(recommended)||'<div class="empty">暂无推荐项</div>';$('wizard-installed-skills').innerHTML=render(installed)||'<div class="empty">尚未发现本机 Skill；cc-switch / Magpie 的 Skill 不会自动覆盖</div>'}
function renderWizard(){const saved=Array.isArray(state.install_targets)?state.install_targets:[];const hostEntries=Object.values(state.agents||{});$('wizard-hooks').innerHTML=hostEntries.map((a,index)=>`<div class="switch-row wizard-hook"><span class="wizard-hook-icon" aria-hidden="true">${esc(a.label.slice(0,2).toUpperCase())}</span><span class="wizard-hook-copy"><strong>${esc(a.label)}</strong><small>${esc(a.level_note)} · ${a.detected?'已检测到本机程序':'未检测到本机程序'} · ${a.relay_installed?'已接入':'未接入'}</small></span><label class="switch"><input class="wizard-hook-check" type="checkbox" aria-label="接入 ${esc(a.label)}" value="${esc(a.id)}" ${saved.includes(a.id)||(!saved.length&&a.detected)?'checked':''}><span class="slider"></span></label></div>`).join('')||'<div class="empty">未发现可配置的 Agent。请先安装支持的命令行工具，或进入自定义安装查看详情。</div>';$('wizard-install-status').textContent=hostEntries.length?`已发现 ${hostEntries.filter(a=>a.detected).length} 个本机 Agent · ${hostEntries.filter(a=>a.relay_installed).length} 个已接入`:'暂无检测结果';wizardSkillChoices();$('wizard-fusion-enabled').checked=(state.fusion||{}).enabled===true;$('wizard-fusion-provider').innerHTML=fusionProviderOptions((state.fusion||{}).provider_id||'');$('wizard-fusion-provider').value=(state.fusion||{}).provider_id||'';$('wizard-commander-enabled').checked=(state.commander||{}).enabled===true;$('wizard-commander-enabled').disabled=!available();$('wizard-commander-note').textContent=available()?'已配置 API 或本地模型。':'请先在第 3 步配置 API 或本地模型。';$('review_notifications').checked=(state.notifications||{}).review_enabled===true;$('wizard-terminal').value=(state.commander||{}).terminal_path||'codex';$('wizard-max-agents').value=(state.commander||{}).max_agents||5;$('wizard-voice-mode').value=(state.voice||{}).mode||'normal';const profile=state.voice_profile||{};$('wizard-profile-tags').innerHTML=(profile.tags||[]).map(tag=>`<span class="stag on">${esc(tag)}</span>`).join('')}
function wizardProgress(value,text){$('wizard-progress-bar').style.width=value+'%';$('wizard-install-status').textContent=text}
async function applyWizardInstall(){const button=event&&event.currentTarget;const targets=[...document.querySelectorAll('.wizard-hook-check:checked')].map(x=>x.value);const skills=[...document.querySelectorAll('.wizard-skill-check:checked')].map(x=>x.value);await withBusy(button,async()=>{wizardProgress(10,`正在向 ${targets.length} 个宿主安装所选 Skill；实际结果返回前不会显示完成。`);try{const data=await api('/api/targets',{method:'POST',body:JSON.stringify({targets,skills})});Object.assign(state,data.config);const errors=Object.entries(data.errors||{});const results=Object.entries(data.results||{});wizardProgress(100,`已处理 ${results.length+errors.length} 项：${errors.length} 项失败。`);const summary=$('wizard-install-summary');if(summary)summary.innerHTML=errors.length?'<strong>未通过项（可重试）：</strong><br>'+errors.map(([id,error])=>`! ${esc((state.agents[id]||{}).label||id)}：${esc(error)}`).join('<br>'):'<strong>全部检查通过。</strong>';$('wizard-install-status').innerHTML=results.map(([id,checks])=>`<strong>${esc((state.agents[id]||{}).label||id)}</strong><br>`+checks.map(c=>`${c.ok?'✓':'!'} ${esc(c.name)}：${esc(c.detail)}`).join('<br>')).join('<br>')+(errors.length?'<br>'+errors.map(([id,error])=>`! ${esc(id)}：${esc(error)}`).join('<br>'):'');render();wizardGo(1);toast(errors.length?'安装已返回，存在失败项':'Hook 与 Skill 安装已完成')}catch(error){wizardProgress(100,'安装请求失败，未报告成功：'+error.message)}},'安装中…')}
function renderWizardModels(){$('wizard-configured-models').textContent=`已配置：API ${providers('api').length} 个，本地 ${providers('local').length} 个，Web Beta ${providers('web').length} 个。保存后可以继续新增，不需要关闭页面。`}
async function wizardImportModels(){const button=event&&event.currentTarget;await withBusy(button,async()=>{try{const data=await api('/api/model-import/discover');$('wizard-model-candidates').innerHTML=(data.candidates||[]).map((p,index)=>`<div class="wizard-model"><div><strong>${esc(p.name)} · ${esc(p.source)}</strong><small>${esc(p.model)} · ${esc(p.endpoint)}</small></div><button class="btn" onclick="importWizardModel(${index})">显式导入</button></div>`).join('')||'<div class="empty">未发现支持的 cc-switch / Magpie Provider。</div>';window.wizardModelCandidates=data.candidates||[];toast(`只读发现 ${window.wizardModelCandidates.length} 个候选；尚未导入或修改来源`)}catch(error){toast(error.message)}},'发现中…')}
async function importWizardModel(index){const candidate=(window.wizardModelCandidates||[])[index];if(!candidate)return;try{const data=await api('/api/model-import',{method:'POST',body:JSON.stringify({id:candidate.id})});Object.assign(state,data.config);render();renderWizardModels();toast('已显式导入并加密保存；来源配置未修改')}catch(error){toast(error.message)}}
async function saveWizardFusion(){try{const data=await api('/api/settings',{method:'POST',body:JSON.stringify({fusion:{enabled:$('wizard-fusion-enabled').checked,provider_id:$('wizard-fusion-provider').value,tool_mode:'readonly'}})});Object.assign(state,data.config);$('wizard-fusion-status').textContent='已保存只读 Fusion 配置';render()}catch(error){toast(error.message)}}
async function saveWizardCommander(){try{const enabled=$('wizard-commander-enabled').checked;const data=await api('/api/settings',{method:'POST',body:JSON.stringify({commander:{enabled,manual_disabled:!enabled,terminal_path:$('wizard-terminal').value.trim(),max_agents:Number($('wizard-max-agents').value)||5},notifications:{review_enabled:$('review_notifications').checked}})});Object.assign(state,data.config);$('wizard-commander-status').textContent='已保存；审查通知默认关闭，开启后仅主审查开始和结束各通知一次';render()}catch(error){toast(error.message)}}
async function renderWizardPeers(){try{const data=await api('/api/messages/peers?scope=recent');$('wizard-peer-summary').innerHTML=(data.agents||[]).map(peerLabel).join('<br>')||'10 分钟内暂无心跳会话。可进入会话协作筛选近期存活或全部历史会话。'}catch(error){$('wizard-peer-summary').textContent=error.message}}
function profileFormData(prefix){const get=name=>$(prefix+name).value.trim();return {profession:get('profession'),age:get('age'),address:get('address'),personality:get('personality'),style:get('style'),prompt:get('prompt')}}
async function saveWizardVoice(){try{let data=await api('/api/settings',{method:'POST',body:JSON.stringify({voice:{mode:$('wizard-voice-mode').value}})});Object.assign(state,data.config);if($('wizardProfileConsent').checked){data=await api((state.voice_profile||{}).saved?'/api/voice-profile/revise':'/api/voice-profile/save',{method:'POST',body:JSON.stringify({...profileFormData('w-'),consent:true,base_content:(state.voice_profile||{}).content||''})});Object.assign(state,data.config);$('wizard-profile-tags').innerHTML=((state.voice_profile||{}).tags||[]).map(tag=>`<span class="stag on">${esc(tag)}</span>`).join('')}$('wizard-voice-status').textContent=$('wizardProfileConsent').checked?'风格与画像已按同意保存':'仅风格已保存；画像未修改'}catch(error){toast(error.message)}}
"""
    page = _replace_once(page, "</head>", f"<style>{css}</style></head>")
    page = _replace_once(page, '<nav class="nav" aria-label="配置中心导航">', '<nav class="nav" aria-label="配置中心导航">' + nav)
    page = _replace_once(page, '<div id="overview" class="view active">', view + '<div id="overview" class="view">')
    page = _replace_once(page, '<button class="active" data-tab="overview">', '<button data-tab="overview">')
    page = _replace_once(page, "async function saveCommander()", javascript + "\nasync function saveCommander()")
    return _replace_once(page, "initTheme();render();", "initTheme();render();renderWizard();wizardGo(0);")


def build_config_page(config: dict[str, Any]) -> str:
    state = json.dumps(config, ensure_ascii=False).replace("</", "<\\/")
    page = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AgentRelay 配置中心</title>
<script>
(()=>{let theme='light';try{const saved=localStorage.getItem('agentrelay-theme');const systemLight=!window.matchMedia||window.matchMedia('(prefers-color-scheme: light)').matches;theme=saved==='light'||saved==='dark'?saved:systemLight?'light':'dark'}catch(_){}document.documentElement.dataset.theme=theme})()
</script>
<style>
:root{--ink:#17212d;--muted:#647182;--paper:#ffffff;--canvas:#f3f6f8;--line:#dce4e8;--mint:#0c9b79;--coral:#e85c45;--sky:#0c6cc7;--shadow:0 18px 42px rgba(23,33,45,.08)}
*{box-sizing:border-box}body{margin:0;background:var(--canvas);color:var(--ink);font:15px/1.55 -apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",sans-serif}
.app{max-width:1240px;margin:auto;padding:34px 24px 76px}.mast{display:flex;align-items:end;justify-content:space-between;gap:20px;margin:10px 0 30px;animation:enter .55s ease both}.brand{font-size:32px;font-weight:730;letter-spacing:0}.brand small{display:block;font-size:13px;font-weight:500;color:var(--muted);margin-top:5px}.mode{border:1px solid var(--line);background:var(--paper);padding:7px 11px;border-radius:7px;font-size:13px;color:var(--muted)}
.layout{display:grid;grid-template-columns:215px minmax(0,1fr);gap:28px}.nav{position:sticky;top:20px;align-self:start}.nav button{display:block;width:100%;border:0;background:transparent;text-align:left;padding:10px 12px;margin:2px 0;border-radius:7px;color:var(--muted);font:inherit;cursor:pointer;transition:background .18s,color .18s,transform .18s}.nav button:hover{background:#e8f0f0;color:var(--ink);transform:translateX(2px)}.nav button.active{background:var(--ink);color:#fff}.view{display:none}.view.active{display:block;animation:enter .42s ease both}.head{display:flex;align-items:end;justify-content:space-between;gap:16px;margin-bottom:16px}.head h1{font-size:24px;margin:0;letter-spacing:0}.hint{margin:4px 0 0;color:var(--muted);font-size:13px}.card{background:var(--paper);border:1px solid var(--line);border-radius:8px;padding:20px;box-shadow:var(--shadow);animation:rise .45s ease both}.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}.stat{font-size:30px;font-weight:700;margin-top:5px}.label{font-size:13px;color:var(--muted)}.stack{display:grid;gap:12px}.provider{display:flex;justify-content:space-between;align-items:center;gap:18px}.provider>div:first-child{min-width:0}.provider strong{display:block}.meta{font-size:13px;color:var(--muted);max-width:540px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.provider .ptitle{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.state{font-size:12px;margin-top:6px;color:var(--muted)}.state b{color:var(--mint)}.state .wait{color:#b16b00}.actions{display:flex;gap:8px;flex-wrap:nowrap;flex:none;align-items:center}.toolbar{display:flex;gap:8px;flex-wrap:wrap}.btn{appearance:none;border:1px solid var(--line);background:#fff;color:var(--ink);border-radius:8px;padding:7px 12px;font:inherit;font-size:13px;font-weight:500;cursor:pointer;box-shadow:0 1px 2px rgba(23,33,45,.05);transition:transform .16s,box-shadow .16s,border-color .16s,background .16s,color .16s}.btn:hover{transform:translateY(-1px);box-shadow:0 4px 12px rgba(23,33,45,.12);border-color:#9fb0b7}.btn:active{transform:translateY(0) scale(.97);box-shadow:none}.btn.primary{border:0;background:linear-gradient(135deg,#1273d4,#0b5cb4);color:#fff;box-shadow:0 2px 8px rgba(12,108,199,.32)}.btn.primary:hover{box-shadow:0 5px 14px rgba(12,108,199,.4)}.btn.danger{background:transparent;border-color:transparent;color:#c0392b;box-shadow:none}.btn.danger:hover{background:#fdf1ef;border-color:#f3d4ce}.stag{font-size:11px;font-weight:600;padding:1px 7px;border-radius:6px;letter-spacing:.2px;white-space:nowrap}.stag.on{background:#e3f5ee;color:#0c9b79;border:1px solid #bfe8d8}.stag.off{background:#f1f3f5;color:#8a94a0;border:1px solid #e2e6ea}.stag.def{background:#eef2f7;color:#5a6b85;border:1px solid #dde4ec}.status{display:inline-flex;align-items:center;font-size:12px;color:var(--muted);margin-right:4px;white-space:nowrap;flex:none}.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;flex:none}.dot.on{background:#0c9b79;box-shadow:0 0 0 3px rgba(12,155,121,.15)}.dot.off{background:#b7bec8;box-shadow:0 0 0 3px rgba(140,150,160,.12)}.empty{padding:26px;border:1px dashed #b9c6ca;border-radius:8px;color:var(--muted);text-align:center}.form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.field{display:flex;flex-direction:column;gap:6px}.field.full{grid-column:1/-1}.field label{font-size:13px;font-weight:600}.field input,.field select{width:100%;border:1px solid var(--line);background:#fff;border-radius:7px;padding:10px;color:var(--ink);font:inherit;outline:0}.field input:focus,.field select:focus{border-color:var(--sky);box-shadow:0 0 0 3px #0c6cc71a}.switch-row{display:flex;align-items:center;justify-content:space-between;gap:12px;border:1px solid var(--line);border-radius:7px;padding:11px 12px}.switch-row small{display:block;color:var(--muted);font-size:12px}.switch{width:42px;height:24px;position:relative;flex:0 0 auto}.switch input{opacity:0;width:0;height:0}.slider{position:absolute;inset:0;background:#b7c2c7;border-radius:99px;cursor:pointer;transition:.18s}.slider:before{content:"";width:18px;height:18px;position:absolute;left:3px;top:3px;background:#fff;border-radius:50%;transition:.18s;box-shadow:0 1px 3px #0003}.switch input:checked+.slider{background:var(--mint)}.switch input:checked+.slider:before{transform:translateX(18px)}.switch input:disabled+.slider{opacity:.45;cursor:not-allowed}.notice{border-left:3px solid var(--sky);padding:10px 12px;background:#edf5fc;color:#33495c;font-size:13px;margin:14px 0}.notice.warn{border-color:#d58917;background:#fff7e8}.check-result{margin-top:14px;font-size:13px;line-height:1.8}.toast{position:fixed;right:22px;bottom:22px;max-width:min(430px,calc(100vw - 44px));padding:12px 15px;background:var(--ink);border-radius:7px;color:#fff;opacity:0;transform:translateY(12px);transition:.22s;pointer-events:none;box-shadow:var(--shadow)}.toast.show{opacity:1;transform:none}.login-state{font-size:13px;color:var(--muted);margin-top:10px}.login-state.ok{color:var(--mint)}
@keyframes enter{from{opacity:0}to{opacity:1}}@keyframes rise{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}@media(max-width:780px){.app{padding:20px 14px 50px}.mast{align-items:start;flex-direction:column}.layout{display:block}.nav{position:static;display:flex;overflow:auto;gap:5px;margin-bottom:18px}.nav button{width:auto;white-space:nowrap}.grid,.form{grid-template-columns:1fr}.field.full{grid-column:auto}.provider{align-items:start;flex-direction:column}.head{align-items:start;flex-direction:column}}
</style>
<style>
:root{
  --bg:#04070d;--bg-soft:#07101c;--surface:rgba(8,17,30,.9);--surface-2:rgba(11,24,41,.78);
  --ink:#e8f5ff;--muted:#7890aa;--dim:#52687f;--line:rgba(120,190,255,.16);--line-strong:rgba(77,217,255,.46);
  --cyan:#53ddff;--cyan-bright:#a4f2ff;--teal:#3ef0c2;--amber:#ffc45d;--red:#ff758c;--violet:#a795ff;
  --shadow:0 24px 70px rgba(0,0,0,.42);--mono:"SFMono-Regular",Consolas,"Liberation Mono",monospace;--display:-apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",sans-serif
}
html{color-scheme:dark;background:var(--bg)}
body{
  min-height:100vh;margin:0;color:var(--ink);font:15px/1.55 var(--display);
  background-color:var(--bg);
  background-image:
    linear-gradient(rgba(69,215,255,.034) 1px,transparent 1px),
    linear-gradient(90deg,rgba(69,215,255,.034) 1px,transparent 1px),
    linear-gradient(180deg,rgba(11,38,66,.55),rgba(4,7,13,0) 42%);
  background-size:44px 44px,44px 44px,100% 100%;background-attachment:fixed
}
body::before{content:"";position:fixed;inset:0;z-index:0;pointer-events:none;opacity:.18;background:repeating-linear-gradient(180deg,transparent 0,transparent 3px,rgba(122,225,255,.08) 4px)}
body::after{content:"";position:fixed;inset:0 0 auto;height:1px;z-index:3;pointer-events:none;background:linear-gradient(90deg,transparent,var(--cyan),transparent);box-shadow:0 0 22px rgba(83,221,255,.75);opacity:.7}
.app{position:relative;z-index:1;max-width:1440px;margin:auto;padding:30px 30px 76px}
.mast{display:flex;align-items:center;justify-content:space-between;gap:24px;margin:0 0 24px;padding:0 2px 22px;border-bottom:1px solid var(--line);animation:enter .55s ease both}
.brand-wrap{display:flex;align-items:center;gap:15px;min-width:0}
.brand-mark{position:relative;display:grid;place-items:center;width:42px;height:42px;flex:none;background:linear-gradient(145deg,rgba(83,221,255,.19),rgba(83,221,255,.03));border:1px solid var(--line-strong);clip-path:polygon(25% 0,75% 0,100% 50%,75% 100%,25% 100%,0 50%);box-shadow:inset 0 0 18px rgba(83,221,255,.15),0 0 24px rgba(83,221,255,.1)}
.brand-mark::before{content:"";width:15px;height:15px;border:2px solid var(--cyan);transform:rotate(45deg);box-shadow:0 0 14px rgba(83,221,255,.7)}
.brand-mark::after{content:"";position:absolute;width:5px;height:5px;background:var(--cyan-bright);border-radius:50%;box-shadow:0 0 12px var(--cyan)}
.brand{font-size:30px;font-weight:760;line-height:1;letter-spacing:.045em;text-transform:uppercase;text-shadow:0 0 30px rgba(83,221,255,.18)}
.brand small{display:block;margin-top:8px;color:var(--muted);font:11px/1.2 var(--mono);font-weight:500;letter-spacing:.16em;text-transform:uppercase}
.mode-shell{display:flex;align-items:center;gap:11px;min-height:48px;padding:8px 12px 8px 14px;border:1px solid var(--line);border-radius:6px;background:linear-gradient(135deg,rgba(11,26,44,.92),rgba(7,14,25,.78));box-shadow:inset 0 1px rgba(255,255,255,.03),0 12px 30px rgba(0,0,0,.2)}
.mode-dot{width:8px;height:8px;flex:none;border-radius:50%;background:var(--teal);box-shadow:0 0 0 4px rgba(62,240,194,.1),0 0 14px rgba(62,240,194,.9);animation:pulse 2.2s ease-in-out infinite}
.mode-copy{display:flex;flex-direction:column;gap:1px}
.mode-copy small{font:9px/1.2 var(--mono);letter-spacing:.15em;color:var(--dim)}
.mode{border:0;border-radius:0;background:transparent;padding:0;font-size:13px;font-weight:650;color:var(--ink);white-space:nowrap}
.mode-meta{padding-left:11px;border-left:1px solid var(--line);font:10px/1 var(--mono);letter-spacing:.12em;color:var(--cyan)}
.layout{display:grid;grid-template-columns:226px minmax(0,1fr);gap:28px;align-items:start}
.nav{position:sticky;top:20px;align-self:start;padding:16px 10px 12px;border:1px solid var(--line);border-radius:8px;background:linear-gradient(180deg,rgba(8,17,30,.94),rgba(5,11,21,.88));box-shadow:var(--shadow);overflow:hidden}
.nav::before{content:"CONTROL INDEX";display:block;margin:0 10px 13px;padding-bottom:11px;border-bottom:1px solid var(--line);color:var(--dim);font:9px/1 var(--mono);letter-spacing:.2em}
.nav::after{content:"";position:absolute;left:0;top:16px;width:2px;height:30px;background:var(--cyan);box-shadow:0 0 18px var(--cyan)}
.nav button{display:flex;align-items:center;gap:10px;width:100%;margin:3px 0;padding:10px 11px;border:1px solid transparent;border-radius:5px;background:transparent;color:var(--muted);text-align:left;font:inherit;font-size:13px;cursor:pointer;transition:color .18s,background .18s,border-color .18s,transform .18s}
.nav button svg{width:16px;height:16px;flex:none;stroke-width:1.6;opacity:.72;transition:opacity .18s,filter .18s}
.nav button:hover{color:var(--ink);background:rgba(83,221,255,.065);border-color:rgba(83,221,255,.12);transform:translateX(2px)}
.nav button:hover svg{opacity:1}
.nav button.active{color:var(--cyan-bright);background:linear-gradient(90deg,rgba(83,221,255,.16),rgba(83,221,255,.025));border-color:rgba(83,221,255,.18);box-shadow:inset 2px 0 var(--cyan)}
.nav button.active svg{opacity:1;filter:drop-shadow(0 0 7px rgba(83,221,255,.45))}
.nav-foot{display:flex;align-items:flex-start;gap:9px;margin:14px 5px 2px;padding:13px 9px 4px;border-top:1px solid var(--line);color:var(--muted);font:10px/1.55 var(--mono);letter-spacing:.06em}
.nav-foot::before{content:"";width:6px;height:6px;flex:none;margin-top:4px;border-radius:50%;background:var(--teal);box-shadow:0 0 10px rgba(62,240,194,.85)}
.view{display:none;min-width:0}
.view.active{display:block;animation:enter .42s ease both}
.head{display:flex;align-items:flex-start;justify-content:space-between;gap:24px;margin:0 0 20px;padding:3px 0 19px 16px;border-left:2px solid var(--cyan);border-bottom:1px solid var(--line)}
.head>div:first-child{min-width:0}
.head>div:first-child::before{content:"SYSTEM MODULE // ACTIVE";display:block;margin-bottom:6px;color:var(--cyan);font:9px/1 var(--mono);letter-spacing:.18em}
.head h1{font-size:27px;line-height:1.15;margin:0;letter-spacing:.01em;font-weight:680}
.hint{margin:6px 0 0;color:var(--muted);font-size:12.5px;line-height:1.7}
.toolbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.btn{appearance:none;display:inline-flex;align-items:center;justify-content:center;gap:7px;min-height:34px;border:1px solid var(--line);padding:7px 12px;border-radius:5px;background:rgba(9,20,35,.8);color:#c8d9eb;font:inherit;font-size:12.5px;font-weight:600;cursor:pointer;box-shadow:inset 0 1px rgba(255,255,255,.025);transition:transform .16s,box-shadow .16s,border-color .16s,background .16s,color .16s}
.btn svg{width:14px;height:14px;stroke-width:1.8}
.btn:hover{transform:translateY(-1px);border-color:rgba(83,221,255,.44);background:rgba(18,38,61,.92);color:var(--ink);box-shadow:0 0 22px rgba(83,221,255,.09),inset 0 1px rgba(255,255,255,.04)}
.btn:active{transform:translateY(0) scale(.98);box-shadow:none}
.btn.primary{border-color:rgba(118,234,255,.8);background:linear-gradient(135deg,#79ecff,#29b9df);color:#03121b;box-shadow:0 0 24px rgba(83,221,255,.16),inset 0 1px rgba(255,255,255,.55)}
.btn.primary:hover{background:linear-gradient(135deg,#9af3ff,#42cce9);color:#020c12;box-shadow:0 0 30px rgba(83,221,255,.3)}
.btn.danger{border-color:transparent;background:transparent;color:#9a6570;box-shadow:none}
.btn.danger:hover{border-color:rgba(255,117,140,.26);background:rgba(255,117,140,.075);color:#ff9cab;box-shadow:none}
.card{position:relative;padding:20px;border:1px solid var(--line);border-radius:8px;background:linear-gradient(145deg,rgba(9,19,33,.94),rgba(5,12,22,.88));box-shadow:var(--shadow),inset 0 1px rgba(255,255,255,.025);animation:rise .45s ease both;overflow:hidden}
.card::before{content:"";position:absolute;left:-1px;top:17px;width:2px;height:34px;background:var(--cyan);box-shadow:0 0 15px rgba(83,221,255,.65)}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.stat-card{min-height:124px;padding:17px 18px 15px;background:linear-gradient(145deg,rgba(10,23,40,.94),rgba(5,12,22,.86))}
.stat-card::after{content:"";position:absolute;right:16px;top:16px;width:36px;height:36px;border-top:1px solid rgba(83,221,255,.26);border-right:1px solid rgba(83,221,255,.26)}
.stat-card:nth-child(1){--stat:var(--cyan)}
.stat-card:nth-child(2){--stat:var(--teal)}
.stat-card:nth-child(3){--stat:var(--amber)}
.stat-top{display:flex;align-items:center;justify-content:space-between;gap:14px;padding-right:46px}
.stat-code{font:9px/1 var(--mono);letter-spacing:.13em;color:var(--dim)}
.stat{font:700 42px/1 var(--mono);margin:13px 0 11px;color:var(--stat);letter-spacing:-.04em;text-shadow:0 0 24px color-mix(in srgb,var(--stat) 35%,transparent)}
.stat-track{height:2px;background:rgba(120,190,255,.1);overflow:hidden}
.stat-track i{display:block;height:100%;background:var(--stat);box-shadow:0 0 12px var(--stat)}
.label{color:var(--muted);font-size:12.5px}
.stack{display:grid;gap:10px}
.section-block{margin-top:26px}
.section-head{display:flex;align-items:flex-end;justify-content:space-between;gap:24px;margin-bottom:12px;padding:0 1px}
.section-head h2{margin:3px 0 0;font-size:17px;line-height:1.25;font-weight:660}
.section-head .hint{max-width:620px;margin:0;text-align:right}
.section-code{display:block;color:var(--cyan);font:9px/1 var(--mono);letter-spacing:.17em}
.provider{display:flex;align-items:center;justify-content:space-between;gap:20px;padding:15px 16px 15px 20px;background:linear-gradient(100deg,rgba(12,26,45,.88),rgba(7,14,26,.82));border-color:rgba(120,190,255,.15)}
.provider::before{top:16px;height:40px;width:3px;background:var(--cyan)}
.provider-local::before{background:var(--teal)}
.provider-api::before{background:var(--amber)}
.provider>div:first-child{display:grid;grid-template-columns:38px minmax(0,1fr);column-gap:12px;align-items:center;min-width:0;flex:1}
.provider-glyph{grid-row:1/4;display:grid;place-items:center;width:36px;height:36px;border:1px solid rgba(83,221,255,.26);border-radius:5px;background:rgba(83,221,255,.075);color:var(--cyan);font:700 12px/1 var(--mono);box-shadow:inset 0 0 16px rgba(83,221,255,.06)}
.provider-local .provider-glyph{border-color:rgba(62,240,194,.25);background:rgba(62,240,194,.07);color:var(--teal)}
.provider-api .provider-glyph{border-color:rgba(255,196,93,.26);background:rgba(255,196,93,.07);color:var(--amber)}
.provider strong{display:block;font-size:15px;font-weight:650;line-height:1.35}
.meta{max-width:620px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--dim);font:10.5px/1.5 var(--mono);letter-spacing:.015em}
.provider .ptitle{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.state{max-width:720px;margin-top:5px;color:var(--muted);font-size:12px;line-height:1.55}
.state b{color:var(--teal);font-weight:620}
.state .wait{color:var(--amber)}
.actions{display:flex;align-items:center;justify-content:flex-end;gap:6px;flex:none;flex-wrap:wrap}
.provider .btn{min-height:31px;padding:6px 9px;border-color:rgba(120,190,255,.14);background:rgba(7,15,27,.56);color:#9fb6cc;font-size:11.5px}
.provider .btn:hover{color:var(--ink)}
.status{display:inline-flex;align-items:center;gap:6px;margin-right:4px;padding:4px 7px;border:1px solid rgba(120,190,255,.13);border-radius:4px;color:var(--muted);font:10px/1 var(--mono);white-space:nowrap;flex:none}
.dot{display:inline-block;width:6px;height:6px;border-radius:50%;flex:none}
.dot.on{background:var(--teal);box-shadow:0 0 0 3px rgba(62,240,194,.08),0 0 9px rgba(62,240,194,.9)}
.dot.off{background:#5d6a78;box-shadow:0 0 0 3px rgba(120,130,140,.08)}
.stag{font-size:10px;font-weight:650;padding:2px 6px;border-radius:3px;letter-spacing:.04em;white-space:nowrap}
.stag.on{border:1px solid rgba(62,240,194,.23);background:rgba(62,240,194,.075);color:var(--teal)}
.stag.off{border:1px solid rgba(120,140,160,.16);background:rgba(120,140,160,.06);color:#8294a6}
.stag.def{border:1px solid rgba(83,221,255,.22);background:rgba(83,221,255,.075);color:var(--cyan)}
.empty{padding:28px;border:1px dashed rgba(120,190,255,.2);border-radius:6px;background:rgba(8,18,31,.48);color:var(--muted);text-align:center;font-size:12.5px}
.target-panel{margin-top:24px}
.target-panel::before{background:var(--violet);box-shadow:0 0 15px rgba(167,149,255,.6)}
.form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.field{display:flex;flex-direction:column;gap:7px;min-width:0}
.field.full{grid-column:1/-1}
.field label{color:#b5c9dd;font-size:12px;font-weight:620;letter-spacing:.025em}
.field input,.field select{width:100%;min-height:39px;border:1px solid rgba(120,190,255,.17);border-radius:5px;padding:9px 11px;background:rgba(4,10,19,.82);color:var(--ink);font:inherit;font-size:13px;outline:0;transition:border-color .18s,box-shadow .18s,background .18s}
.field input::placeholder{color:#4e6378}
.field input:focus,.field select:focus{border-color:rgba(83,221,255,.6);background:rgba(5,13,24,.95);box-shadow:0 0 0 3px rgba(83,221,255,.08),0 0 20px rgba(83,221,255,.07)}
.field select{appearance:none;background-image:linear-gradient(45deg,transparent 50%,var(--cyan) 50%),linear-gradient(135deg,var(--cyan) 50%,transparent 50%);background-position:calc(100% - 17px) 16px,calc(100% - 12px) 16px;background-size:5px 5px;background-repeat:no-repeat}
.switch-row{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:11px 12px;border:1px solid rgba(120,190,255,.14);border-radius:5px;background:rgba(8,18,31,.55)}
.switch-row small{display:block;margin-top:2px;color:var(--muted);font-size:11.5px;line-height:1.5}
.switch{position:relative;width:42px;height:23px;flex:0 0 auto}
.switch input{opacity:0;width:0;height:0}
.slider{position:absolute;inset:0;border:1px solid rgba(120,190,255,.2);border-radius:99px;background:#162131;cursor:pointer;transition:.18s}
.slider:before{content:"";position:absolute;left:3px;top:3px;width:15px;height:15px;border-radius:50%;background:#718399;transition:.18s;box-shadow:0 1px 3px #0006}
.switch input:checked+.slider{border-color:rgba(62,240,194,.52);background:rgba(62,240,194,.17);box-shadow:0 0 16px rgba(62,240,194,.12)}
.switch input:checked+.slider:before{transform:translateX(19px);background:var(--teal);box-shadow:0 0 10px rgba(62,240,194,.8)}
.switch input:disabled+.slider{opacity:.35;cursor:not-allowed}
.notice{margin:14px 0;padding:11px 13px;border:1px solid rgba(83,221,255,.17);border-left:3px solid var(--cyan);border-radius:4px;background:rgba(25,88,118,.13);color:#a8c9df;font-size:12.5px;line-height:1.65}
.notice.warn{border-color:rgba(255,196,93,.18);border-left-color:var(--amber);background:rgba(118,78,12,.16);color:#dfc58f}
.check-result{margin-top:14px;color:var(--muted);font:11.5px/1.85 var(--mono);overflow-wrap:anywhere}
.toast{position:fixed;right:22px;bottom:22px;z-index:20;max-width:min(430px,calc(100vw - 44px));padding:12px 15px;border:1px solid rgba(83,221,255,.38);border-radius:5px;background:rgba(6,16,28,.96);color:var(--ink);font-size:12.5px;opacity:0;transform:translateY(12px);transition:.22s;pointer-events:none;box-shadow:0 18px 50px rgba(0,0,0,.5),0 0 28px rgba(83,221,255,.1)}
.toast.show{opacity:1;transform:none}
.login-state{margin-top:10px;color:var(--muted);font:11.5px/1.6 var(--mono)}
.login-state.ok{color:var(--teal)}
h2{font-size:18px;line-height:1.3;margin:0 0 10px;letter-spacing:.01em}
code{color:var(--cyan-bright);font-family:var(--mono);font-size:12px;word-break:break-all}
@keyframes enter{from{opacity:0}to{opacity:1}}
@keyframes rise{from{opacity:0;transform:translateY(9px)}to{opacity:1;transform:none}}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.45}}
@media(max-width:1120px){.app{padding:24px 22px 64px}.layout{grid-template-columns:206px minmax(0,1fr);gap:20px}.provider{align-items:flex-start}.provider>div:first-child{flex-basis:100%}.actions{justify-content:flex-start}.head{gap:16px}}
@media(max-width:900px){.layout{display:block}.nav{position:static;display:flex;gap:4px;padding:9px;margin-bottom:20px;overflow:auto;scrollbar-width:none}.nav::-webkit-scrollbar{display:none}.nav::before,.nav::after,.nav-foot{display:none}.nav button{width:auto;min-width:max-content;margin:0;padding:9px 11px}.nav button.active{box-shadow:inset 0 -2px var(--cyan)}.grid{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:760px){.app{padding:20px 15px 52px}.mast{align-items:flex-start;flex-direction:column;gap:15px}.brand{font-size:27px}.mode-shell{width:100%;justify-content:flex-start}.mode-meta{margin-left:auto}.head{align-items:flex-start;flex-direction:column;gap:14px;padding-left:13px}.head h1{font-size:24px}.section-head{align-items:flex-start;flex-direction:column;gap:5px}.section-head .hint{max-width:none;text-align:left}.grid,.form{grid-template-columns:1fr}.field.full{grid-column:auto}.provider{align-items:flex-start;flex-direction:column}.provider>div:first-child{width:100%}.actions{width:100%;justify-content:flex-start}.toolbar{width:100%}.head .toolbar .btn{flex:1}.stat-card{min-height:106px}.stat{margin:9px 0 8px;font-size:36px}}
@media(max-width:460px){.app{padding:17px 11px 42px}.brand-wrap{gap:11px}.brand-mark{width:36px;height:36px}.brand{font-size:23px}.brand small{font-size:9px;letter-spacing:.11em}.mode-shell{padding:8px 10px}.mode-meta{display:none}.head{padding-right:0}.toolbar{display:grid;grid-template-columns:1fr;width:100%}.head .toolbar .btn{width:100%}.provider{padding:14px 12px 14px 16px}.provider>div:first-child{grid-template-columns:34px minmax(0,1fr);column-gap:10px}.provider-glyph{width:32px;height:32px}.actions .btn{flex:1;min-width:80px}.status{width:100%;justify-content:center}.card{padding:16px 14px}.section-head .hint{font-size:11.5px}}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation-duration:.01ms!important;animation-iteration-count:1!important;scroll-behavior:auto!important;transition-duration:.01ms!important}}
/* Dual-theme layout, motion, and spacing */
html{background:var(--bg);transition:background-color .42s ease}
body{transition:background-color .42s ease,color .32s ease}
body::before,body::after{transition:opacity .42s ease,background .42s ease}
body::after{background-size:220% 100%;animation:topSignal 7s linear infinite}
.app{max-width:1500px;padding:38px 38px 100px}
.mast{gap:28px;margin-bottom:32px;padding-bottom:26px}
.mast-actions{display:flex;align-items:center;gap:14px;margin-left:auto}
.theme-switch{display:inline-flex;align-items:center;gap:3px;padding:4px;border:1px solid var(--line);border-radius:7px;background:rgba(6,15,27,.76);box-shadow:inset 0 1px rgba(255,255,255,.025)}
.theme-btn{position:relative;display:grid;place-items:center;width:36px;height:34px;border:1px solid transparent;border-radius:4px;background:transparent;color:var(--muted);cursor:pointer;transition:color .22s,background .22s,border-color .22s,transform .22s,box-shadow .22s}
.theme-btn svg{width:16px;height:16px;stroke-width:1.75;transition:transform .32s cubic-bezier(.2,.8,.2,1),filter .22s}
.theme-btn:hover{color:var(--ink);background:rgba(83,221,255,.07);transform:translateY(-1px)}
.theme-btn:hover svg{transform:rotate(-8deg) scale(1.06)}
.theme-btn.active{color:var(--cyan-bright);border-color:rgba(83,221,255,.22);background:rgba(83,221,255,.11);box-shadow:inset 0 0 14px rgba(83,221,255,.08)}
.theme-btn.active svg{filter:drop-shadow(0 0 7px rgba(83,221,255,.5))}
.layout{grid-template-columns:244px minmax(0,1fr);gap:36px}
.nav{padding:18px 12px 14px;border-radius:10px}
.nav::before{margin:0 11px 16px;padding-bottom:13px}
.nav button{gap:12px;margin:4px 0;padding:12px 13px}
.nav button.active svg{animation:navIconPulse 2.8s ease-in-out infinite}
.nav-foot{margin:17px 6px 2px;padding:15px 10px 4px}
.head{gap:28px;margin-bottom:32px;padding:8px 0 26px 18px}
.head h1{font-size:29px}
.head .toolbar{gap:10px}
.hint{line-height:1.75}
.grid{gap:20px}
.card{padding:24px;border-radius:10px;animation-name:cardIn;animation-duration:.58s;animation-timing-function:cubic-bezier(.16,.8,.24,1);animation-fill-mode:backwards;transition:translate .24s ease,border-color .24s ease,box-shadow .24s ease,background .36s ease}
.stat-card{min-height:142px;padding:20px 21px 18px}
.stat-top{padding-right:50px}
.stat{margin:16px 0 14px}
.stat-track i{background-size:180% 100%;animation:trackFlow 3.8s ease-in-out infinite}
.stack{gap:18px}
.section-block{margin-top:44px}
.section-head{gap:28px;margin-bottom:18px}
.provider{gap:24px;padding:20px 20px 20px 24px;transition:translate .24s ease,border-color .24s ease,box-shadow .24s ease,background .36s ease}
.provider:hover,.stat-card:hover{translate:0 -3px;border-color:rgba(83,221,255,.34);box-shadow:0 18px 46px rgba(0,0,0,.32),0 0 24px rgba(83,221,255,.055)}
.provider>div:first-child{column-gap:14px}
.actions{gap:8px}
.form{gap:24px}
.field{gap:8px}
.switch-row{gap:16px;padding:14px 15px}
.notice{margin:18px 0;padding:13px 15px}
.check-result{margin-top:18px}
.card>.form+.toolbar,.card>.notice+.toolbar,.card>.form+.notice,.card>.check-result+.toolbar{margin-top:22px}
.form-slot:not(:empty){margin-top:24px}
.router-card{margin-top:24px}
.target-panel{margin-top:32px}
.view.active{animation:viewReveal .5s cubic-bezier(.16,.8,.24,1) both}
@keyframes cardIn{from{opacity:0;transform:translateY(16px) scale(.992)}to{opacity:1;transform:none}}
@keyframes viewReveal{from{opacity:0;transform:translateY(12px);filter:blur(2px)}to{opacity:1;transform:none;filter:none}}
@keyframes navIconPulse{0%,100%{transform:translateY(0) scale(1)}50%{transform:translateY(-1px) scale(1.08)}}
@keyframes trackFlow{0%,100%{background-position:0 0;opacity:.78}50%{background-position:100% 0;opacity:1}}
@keyframes topSignal{0%{background-position:100% 0}100%{background-position:-120% 0}}
::view-transition-old(root),::view-transition-new(root){animation-duration:.42s;animation-timing-function:cubic-bezier(.2,.8,.2,1)}
::view-transition-group(root){animation-duration:.42s}

/* GitHub-inspired light theme */
html[data-theme="light"]{
  color-scheme:light;
  --bg:#f6f8fa;--bg-soft:#ffffff;--surface:#ffffff;--surface-2:#f6f8fa;
  --ink:#1f2328;--muted:#656d76;--dim:#8c959f;--line:#d0d7de;--line-strong:#afb8c1;
  --cyan:#0969da;--cyan-bright:#0550ae;--teal:#1a7f37;--amber:#9a6700;--red:#cf222e;--violet:#8250df;
  --shadow:0 1px 3px rgba(31,35,40,.06),0 8px 24px rgba(140,149,159,.12)
}
html[data-theme="light"] body{
  color:var(--ink);background-color:#f6f8fa;
  background-image:radial-gradient(circle at 1px 1px,rgba(140,149,159,.25) 1px,transparent 1.2px),linear-gradient(180deg,#fff 0,#f6f8fa 360px);
  background-size:24px 24px,100% 100%;
}
html[data-theme="light"] body::before{opacity:0}
html[data-theme="light"] body::after{display:none}
html[data-theme="light"] .brand-mark{clip-path:none;border-radius:9px;border-color:#afb8c1;background:linear-gradient(145deg,#f6f8fa,#fff);box-shadow:0 1px 3px rgba(31,35,40,.1),inset 0 1px #fff}
html[data-theme="light"] .brand-mark::before{width:13px;height:13px;border:2px solid #0969da;border-radius:3px;transform:none;box-shadow:none}
html[data-theme="light"] .brand-mark::after{width:5px;height:5px;background:#1f883d;box-shadow:none}
html[data-theme="light"] .brand{color:#1f2328;font-weight:700;letter-spacing:-.025em;text-transform:none;text-shadow:none}
html[data-theme="light"] .brand small{color:#656d76;letter-spacing:.08em;text-transform:none}
html[data-theme="light"] .mast{border-bottom-color:#d8dee4}
html[data-theme="light"] .theme-switch{border-color:#d0d7de;background:#fff;box-shadow:0 1px 2px rgba(31,35,40,.04)}
html[data-theme="light"] .theme-btn{color:#656d76}
html[data-theme="light"] .theme-btn:hover{color:#24292f;background:#f6f8fa}
html[data-theme="light"] .theme-btn.active{color:#0969da;border-color:#b6d7ff;background:#ddf4ff;box-shadow:none}
html[data-theme="light"] .theme-btn.active svg{filter:none}
html[data-theme="light"] .mode-shell{border-color:#d0d7de;background:#fff;box-shadow:0 1px 3px rgba(31,35,40,.06)}
html[data-theme="light"] .mode-dot{background:#1a7f37;box-shadow:0 0 0 3px rgba(26,127,55,.1);animation:none}
html[data-theme="light"] .mode-copy small{color:#8c959f}
html[data-theme="light"] .mode{background:transparent;color:#1f2328}
html[data-theme="light"] .mode-meta{border-left-color:#d8dee4;color:#0969da}
html[data-theme="light"] .nav{border-color:#d0d7de;border-radius:8px;background:#fff;box-shadow:0 1px 3px rgba(31,35,40,.06),0 8px 24px rgba(140,149,159,.08)}
html[data-theme="light"] .nav::before{content:"NAVIGATION";border-bottom-color:#d8dee4;color:#8c959f;letter-spacing:.12em}
html[data-theme="light"] .nav::after{display:none}
html[data-theme="light"] .nav button{color:#57606a}
html[data-theme="light"] .nav button:hover{color:#24292f;background:#f6f8fa;border-color:#d0d7de;transform:translateX(1px)}
html[data-theme="light"] .nav button.active{color:#0969da;background:#ddf4ff;border-color:#b6d7ff;box-shadow:inset 2px 0 #0969da}
html[data-theme="light"] .nav button.active svg{filter:none}
html[data-theme="light"] .nav-foot{border-top-color:#d8dee4;color:#8c959f}
html[data-theme="light"] .nav-foot::before{background:#1a7f37;box-shadow:none}
html[data-theme="light"] .head{border-left-color:#0969da;border-bottom-color:#d8dee4}
html[data-theme="light"] .head>div:first-child::before{content:"CONFIGURATION // READY";color:#656d76}
html[data-theme="light"] .head h1{color:#1f2328}
html[data-theme="light"] .hint{color:#656d76}
html[data-theme="light"] .btn{border-color:#d0d7de;background:#f6f8fa;color:#24292f;box-shadow:0 1px 0 rgba(31,35,40,.04);transition:transform .18s,box-shadow .18s,border-color .18s,background .18s,color .18s}
html[data-theme="light"] .btn:hover{border-color:#8c959f;background:#f3f4f6;color:#24292f;box-shadow:0 3px 8px rgba(31,35,40,.08)}
html[data-theme="light"] .btn.primary{border-color:rgba(31,136,61,.9);background:#1f883d;color:#fff;box-shadow:0 1px 0 rgba(31,35,40,.1)}
html[data-theme="light"] .btn.primary:hover{border-color:#1a7f37;background:#1a7f37;color:#fff;box-shadow:0 4px 12px rgba(26,127,55,.2)}
html[data-theme="light"] .btn.danger{color:#cf222e;background:transparent}
html[data-theme="light"] .btn.danger:hover{border-color:rgba(207,34,46,.3);background:#ffebe9;color:#a40e26;box-shadow:none}
html[data-theme="light"] .card{border-color:#d0d7de;background:#fff;box-shadow:0 1px 3px rgba(31,35,40,.06),0 8px 24px rgba(140,149,159,.08)}
html[data-theme="light"] .card::before,html[data-theme="light"] .provider::before,html[data-theme="light"] .stat-card::after,html[data-theme="light"] .target-panel::before{display:none}
html[data-theme="light"] .stat-card{background:linear-gradient(145deg,#fff,#f6f8fa)}
html[data-theme="light"] .stat-card:nth-child(1){--stat:#0969da}
html[data-theme="light"] .stat-card:nth-child(2){--stat:#1a7f37}
html[data-theme="light"] .stat-card:nth-child(3){--stat:#9a6700}
html[data-theme="light"] .stat{text-shadow:none}
html[data-theme="light"] .stat-track{background:#eaeef2}
html[data-theme="light"] .stat-track i{box-shadow:none}
html[data-theme="light"] .label{color:#656d76}
html[data-theme="light"] .section-code{color:#656d76}
html[data-theme="light"] .section-head h2,html[data-theme="light"] h2{color:#1f2328}
html[data-theme="light"] .provider{border-color:#d0d7de;background:#fff}
html[data-theme="light"] .provider:hover,html[data-theme="light"] .stat-card:hover{border-color:#afb8c1;box-shadow:0 8px 24px rgba(140,149,159,.16);translate:0 -2px}
html[data-theme="light"] .provider-glyph{border-color:#b6d7ff;background:#ddf4ff;color:#0969da;box-shadow:none}
html[data-theme="light"] .provider-local .provider-glyph{border-color:#aceebb;background:#dafbe1;color:#1a7f37}
html[data-theme="light"] .provider-api .provider-glyph{border-color:#eac54f;background:#fff8c5;color:#9a6700}
html[data-theme="light"] .provider strong{color:#1f2328}
html[data-theme="light"] .meta{color:#8c959f}
html[data-theme="light"] .state{color:#656d76}
html[data-theme="light"] .state b{color:#1a7f37}
html[data-theme="light"] .state .wait{color:#9a6700}
html[data-theme="light"] .provider .btn{border-color:#d0d7de;background:#f6f8fa;color:#24292f}
html[data-theme="light"] .provider .btn:hover{color:#0969da}
html[data-theme="light"] .status{border-color:#d0d7de;background:#fff;color:#656d76}
html[data-theme="light"] .dot.on{background:#1a7f37;box-shadow:0 0 0 3px rgba(26,127,55,.1)}
html[data-theme="light"] .dot.off{background:#afb8c1;box-shadow:0 0 0 3px rgba(175,184,193,.12)}
html[data-theme="light"] .stag.on{border-color:#aceebb;background:#dafbe1;color:#1a7f37}
html[data-theme="light"] .stag.off{border-color:#d0d7de;background:#f6f8fa;color:#656d76}
html[data-theme="light"] .stag.def{border-color:#b6d7ff;background:#ddf4ff;color:#0969da}
html[data-theme="light"] .empty{border-color:#d0d7de;background:#f6f8fa;color:#656d76}
html[data-theme="light"] .field label{color:#24292f}
html[data-theme="light"] .field input,html[data-theme="light"] .field select{border-color:#d0d7de;background:#fff;color:#1f2328}
html[data-theme="light"] .field input::placeholder{color:#8c959f}
html[data-theme="light"] .field input:focus,html[data-theme="light"] .field select:focus{border-color:#0969da;background:#fff;box-shadow:0 0 0 3px rgba(9,105,218,.15)}
html[data-theme="light"] .field select{background-image:linear-gradient(45deg,transparent 50%,#656d76 50%),linear-gradient(135deg,#656d76 50%,transparent 50%)}
html[data-theme="light"] .switch-row{border-color:#d0d7de;background:#f6f8fa}
html[data-theme="light"] .switch-row small{color:#656d76}
html[data-theme="light"] .slider{border-color:#d0d7de;background:#eaeef2}
html[data-theme="light"] .slider:before{background:#fff;box-shadow:0 1px 2px rgba(31,35,40,.18)}
html[data-theme="light"] .switch input:checked+.slider{border-color:#1f883d;background:#1f883d;box-shadow:none}
html[data-theme="light"] .switch input:checked+.slider:before{background:#fff;box-shadow:0 1px 2px rgba(31,35,40,.2)}
html[data-theme="light"] .notice{border-color:#b6d7ff;border-left-color:#0969da;background:#ddf4ff;color:#24292f}
html[data-theme="light"] .notice.warn{border-color:#eac54f;border-left-color:#9a6700;background:#fff8c5;color:#3d2c00}
html[data-theme="light"] .check-result,html[data-theme="light"] .login-state{color:#656d76}
html[data-theme="light"] .login-state.ok{color:#1a7f37}
html[data-theme="light"] .toast{border-color:#424a53;background:#24292f;color:#fff;box-shadow:0 12px 32px rgba(31,35,40,.24)}
html[data-theme="light"] code{color:#0550ae}
@media(max-width:1120px){
  .app{padding:30px 25px 78px}.layout{grid-template-columns:218px minmax(0,1fr);gap:24px}.head{gap:18px}.head h1{font-size:26px}.provider{padding:18px}
}
@media(max-width:900px){
  .nav{padding:10px}.nav button{padding:10px 12px}.mast-actions{gap:10px}.head{padding-left:15px}
}
@media(max-width:760px){
  .app{padding:22px 16px 58px}.mast{gap:18px;margin-bottom:28px;padding-bottom:21px}.mast-actions{width:100%;align-items:stretch}.mode-shell{width:auto;flex:1}.head{gap:16px;margin-bottom:26px;padding-bottom:20px}.head h1{font-size:25px}.grid,.form{gap:18px}.stack{gap:16px}.section-block{margin-top:36px}.provider{padding:18px 17px 18px 20px}.card{padding:20px 18px}.switch-row{padding:13px 14px}.actions{gap:7px}.card>.form+.toolbar,.card>.notice+.toolbar,.card>.form+.notice,.card>.check-result+.toolbar{margin-top:20px}.form-slot:not(:empty),.router-card{margin-top:20px}.target-panel{margin-top:26px}
}
@media(max-width:460px){
  .app{padding:18px 12px 46px}.mast-actions{gap:8px}.theme-switch{padding:3px}.theme-btn{width:34px;height:32px}.mode-shell{padding:7px 9px}.head h1{font-size:23px}.card{padding:17px 15px}.provider{padding:16px 13px 16px 17px}.section-block{margin-top:30px}.grid,.form{gap:16px}.stack{gap:14px}
}
/* Calm workspace refresh — shared by both themes */
:root{--radius:12px;--radius-sm:8px;--accent:#58a6ff;--accent-soft:rgba(88,166,255,.12);--panel:rgba(13,23,36,.92);--panel-soft:rgba(17,30,47,.8)}
html{--bg:#0b111b;--ink:#e6edf3;--muted:#8b9bad;--dim:#65758a;--line:#223147;--line-strong:#36506e;--cyan:#58a6ff;--cyan-bright:#79b8ff;--teal:#3fb68b;--amber:#d29922;--shadow:0 12px 32px rgba(0,0,0,.16)}
body{background:#0b111b;background-image:radial-gradient(ellipse 80% 45% at 50% -10%,rgba(56,139,253,.12),transparent);background-size:100% 100%;background-attachment:fixed}
body::before,body::after{display:none}
.app{max-width:1440px;padding:28px 36px 72px}
.mast{gap:24px;margin-bottom:24px;padding:0 0 22px;border-bottom:1px solid var(--line)}
.brand-mark{width:40px;height:40px;clip-path:none;border-radius:11px;border-color:rgba(88,166,255,.32);background:linear-gradient(145deg,rgba(88,166,255,.18),rgba(63,182,139,.07));box-shadow:none}
.brand-mark::before{border-color:var(--cyan);border-radius:3px;transform:rotate(45deg);box-shadow:none}
.brand-mark::after{background:var(--teal);box-shadow:none}
.brand{font-size:25px;font-weight:700;letter-spacing:-.02em;text-transform:none;text-shadow:none}
.brand small{font:11px/1.4 var(--display);letter-spacing:.03em;text-transform:none;color:var(--muted)}
.mast-actions{gap:10px}
.mode-shell{min-height:40px;padding:7px 11px;border-color:var(--line);border-radius:var(--radius-sm);background:var(--panel);box-shadow:none}
.mode-dot{width:7px;height:7px;background:var(--teal);box-shadow:0 0 0 3px rgba(63,182,139,.12);animation:none}
.mode-copy small,.mode-meta{display:none}.mode{font-size:12px;font-weight:550;color:var(--muted)}
.theme-switch{padding:3px;border-color:var(--line);border-radius:var(--radius-sm);background:var(--panel);box-shadow:none}
.theme-btn{width:32px;height:30px;border-radius:6px}.theme-btn:hover{transform:none;background:var(--accent-soft)}
.theme-btn.active{color:var(--cyan-bright);border-color:transparent;background:var(--accent-soft);box-shadow:none}.theme-btn.active svg{filter:none}
.layout{grid-template-columns:210px minmax(0,1fr);gap:32px}
.nav{padding:12px 10px;border-color:var(--line);border-radius:var(--radius);background:var(--panel);box-shadow:none;overflow:visible}
.nav::before{content:'工作台';margin:3px 10px 12px;padding-bottom:12px;color:var(--dim);font:10px/1.4 var(--display);letter-spacing:.08em}.nav::after{display:none}
.nav button{gap:11px;margin:2px 0;padding:10px 11px;border-radius:7px;font-size:13px;color:var(--muted)}
.nav button:hover{color:var(--ink);background:var(--accent-soft);border-color:transparent;transform:none}.nav button svg{opacity:1;width:16px}
.nav button.active{color:var(--cyan-bright);background:var(--accent-soft);border-color:transparent;box-shadow:none}.nav button.active svg{filter:none;animation:none}
.nav-foot{margin:12px 7px 0;padding:12px 4px 2px;font:10px/1.65 var(--display);letter-spacing:0;color:var(--dim)}.nav-foot::before{background:var(--teal);box-shadow:none;width:5px;height:5px}
.head{gap:24px;margin-bottom:24px;padding:0 0 20px;border-left:0;border-bottom:1px solid var(--line)}
.head>div:first-child::before{display:none}.head h1{font-size:25px;font-weight:680;letter-spacing:-.02em}.hint{font-size:13px;line-height:1.65;color:var(--muted)}
.btn{min-height:34px;padding:7px 12px;border-color:var(--line);border-radius:7px;background:var(--panel-soft);color:var(--ink);font-size:12px;font-weight:550;box-shadow:none}
.btn:hover{transform:none;border-color:var(--line-strong);background:var(--accent-soft);color:var(--cyan-bright);box-shadow:none}.btn:active{transform:translateY(1px)}
.btn.primary{border-color:#1f6feb;background:#1f6feb;color:#fff;box-shadow:none}.btn.primary:hover{border-color:#388bfd;background:#388bfd;color:#fff;box-shadow:none}
.btn.danger{color:#d17b85}.btn.danger:hover{border-color:rgba(248,81,73,.3);background:rgba(248,81,73,.08);color:#ff9492;box-shadow:none}
.btn:focus-visible,.nav button:focus-visible,.theme-btn:focus-visible{outline:2px solid var(--cyan);outline-offset:2px}
.card{padding:20px;border-color:var(--line);border-radius:var(--radius);background:var(--panel);box-shadow:none;animation:none;transition:border-color .18s,background .18s}.card::before,.target-panel::before{display:none}
.grid{gap:14px}.stat-card{min-height:112px;padding:16px 18px;background:var(--panel)}.stat-card::after{display:none}.stat-card:hover{translate:none;border-color:var(--line-strong);box-shadow:none}
.stat-top{padding-right:0;gap:10px}.stat-code{font:10px/1.4 var(--display);letter-spacing:0;color:var(--dim)}.label{font-size:12px;color:var(--muted)}
.stat{margin:12px 0 11px;font:650 30px/1 var(--mono);letter-spacing:-.04em;text-shadow:none}.stat-track{height:3px;border-radius:3px;background:var(--line)}.stat-track i{box-shadow:none;animation:none}
.section-block{margin-top:30px}.section-head{gap:20px;margin-bottom:14px}.section-head h2{font-size:17px}.section-head .hint{max-width:580px;font-size:12px;text-align:right}.section-code{font:10px/1.4 var(--display);letter-spacing:.06em;color:var(--dim)}
.stack{gap:12px}.provider{gap:22px;padding:18px 20px;border-color:var(--line);background:var(--panel)}.provider:hover{translate:none;border-color:var(--line-strong);box-shadow:none}
.provider>div:first-child{grid-template-columns:40px minmax(0,1fr);column-gap:13px}.provider-glyph{width:38px;height:38px;border-radius:9px;background:var(--accent-soft);border-color:rgba(88,166,255,.22);color:var(--cyan);box-shadow:none;font-size:13px}
.provider-local .provider-glyph{background:rgba(63,182,139,.1);border-color:rgba(63,182,139,.22);color:var(--teal)}.provider-api .provider-glyph{background:rgba(210,153,34,.1);border-color:rgba(210,153,34,.22);color:var(--amber)}
.provider strong{font-size:14px}.meta{max-width:620px;font:11px/1.5 var(--mono);letter-spacing:0;color:var(--dim)}.state{font-size:12px;line-height:1.65;color:var(--muted)}.state b{color:var(--teal);font-weight:550}
.actions{gap:6px;max-width:330px}.provider .btn{min-height:29px;padding:5px 9px;border-color:var(--line);background:transparent;font-size:11px}.provider .btn:hover{color:var(--cyan-bright);background:var(--accent-soft)}
.status{padding:4px 6px;border-color:var(--line);border-radius:6px;font:10px/1.3 var(--display);color:var(--muted)}.dot.on{background:var(--teal);box-shadow:none}.dot.off{background:var(--dim);box-shadow:none}
.stag{padding:2px 6px;border-radius:5px;font-size:10px;font-weight:550;letter-spacing:0}.stag.on{border-color:rgba(63,182,139,.25);background:rgba(63,182,139,.1);color:var(--teal)}.stag.def{border-color:rgba(88,166,255,.25);background:var(--accent-soft);color:var(--cyan-bright)}
.form{gap:18px}.field{gap:7px}.field label{font-size:12px;font-weight:550;color:var(--ink)}.field input,.field select{min-height:39px;padding:9px 11px;border-color:var(--line);border-radius:7px;background:#0b1421;color:var(--ink);font-size:13px}
.field input:focus,.field select:focus{border-color:var(--cyan);background:#0b1421;box-shadow:0 0 0 3px rgba(88,166,255,.12)}.field select{background-image:linear-gradient(45deg,transparent 50%,var(--muted) 50%),linear-gradient(135deg,var(--muted) 50%,transparent 50%)}
.switch-row{padding:12px 14px;border-color:var(--line);border-radius:8px;background:var(--panel-soft)}.switch-row small{font-size:12px;color:var(--muted)}
.skill-catalog{margin-top:24px;padding-top:22px;border-top:1px solid var(--line)}
.skill-head{margin-bottom:12px}.skill-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.skill-box{display:flex;align-items:flex-start;gap:11px;min-width:0;padding:13px 14px;border:1px solid var(--line);border-radius:8px;background:var(--panel-soft);cursor:pointer;transition:border-color .18s,background .18s,box-shadow .18s}
.skill-box:hover{border-color:var(--line-strong);background:var(--accent-soft)}
.skill-box:has(.skill-check:checked){border-color:rgba(63,182,139,.5);background:rgba(63,182,139,.08);box-shadow:inset 3px 0 var(--teal)}
.skill-box.restricted{cursor:not-allowed;opacity:.68;border-style:dashed}
.skill-box.restricted:hover{border-color:var(--line);background:var(--panel-soft)}
.skill-box.restricted .skill-copy strong{color:var(--muted)}
.skill-check{width:16px;height:16px;flex:none;margin:3px 0 0;accent-color:var(--teal)}
.skill-copy{display:block;min-width:0}.skill-copy strong{display:block;color:var(--ink);font-size:13px;line-height:1.35}.skill-copy small{display:block;margin-top:3px;color:var(--dim);font:10px/1.4 var(--mono);overflow-wrap:anywhere}.skill-copy span{display:block;margin-top:7px;color:var(--muted);font-size:11.5px;line-height:1.55}
.skill-meta{margin:11px 1px 0;color:var(--dim);font:10.5px/1.55 var(--mono);overflow-wrap:anywhere}
.switch input:checked+.slider{border-color:var(--teal);background:rgba(63,182,139,.22);box-shadow:none}.switch input:checked+.slider:before{background:var(--teal);box-shadow:none}.switch input:focus-visible+.slider{outline:2px solid var(--cyan);outline-offset:3px}
.notice{margin:16px 0;padding:12px 14px;border-color:var(--line);border-left:3px solid var(--cyan);border-radius:7px;background:var(--accent-soft);color:var(--muted);font-size:12px}.notice.warn{border-color:rgba(210,153,34,.25);border-left-color:var(--amber);background:rgba(210,153,34,.08);color:#d8bd83}
.empty{padding:28px;border-color:var(--line);border-radius:var(--radius);background:var(--panel);color:var(--muted)}
.target-panel{margin-top:28px}.target-panel>.stack .switch-row{background:transparent}.form-slot:not(:empty),.router-card{margin-top:20px}.toast{border-color:var(--line-strong);border-radius:8px;background:#162337;box-shadow:0 12px 32px rgba(0,0,0,.25)}
html[data-theme="light"]{--panel:#fff;--panel-soft:#f6f8fa;--accent:#0969da;--accent-soft:#ddf4ff;--cyan:#0969da;--cyan-bright:#0550ae;--teal:#1a7f37;--line:#d8dee4;--line-strong:#afb8c1}
html[data-theme="light"] body{background:#f6f8fa;background-image:linear-gradient(180deg,#fff 0,#f6f8fa 320px);background-size:100% 100%}
html[data-theme="light"] .brand-mark{border-color:#b6d7ff;background:#ddf4ff;box-shadow:none}html[data-theme="light"] .brand-mark::before{border-color:#0969da;border-radius:3px;transform:rotate(45deg)}
html[data-theme="light"] .brand{font-size:25px}html[data-theme="light"] .brand small{font-size:11px;letter-spacing:.03em}
html[data-theme="light"] .mode-shell,html[data-theme="light"] .theme-switch,html[data-theme="light"] .nav,html[data-theme="light"] .card,html[data-theme="light"] .stat-card,html[data-theme="light"] .provider{border-color:var(--line);background:var(--panel);box-shadow:none}
html[data-theme="light"] .nav button.active{background:#ddf4ff;border-color:transparent;box-shadow:none}html[data-theme="light"] .theme-btn.active{border-color:transparent}
html[data-theme="light"] .btn{border-color:var(--line);background:#fff;color:#24292f;box-shadow:none}html[data-theme="light"] .btn:hover{background:#f0f6ff;border-color:#b6d7ff;color:#0969da;box-shadow:none}
html[data-theme="light"] .btn.primary{border-color:#1f883d;background:#1f883d;color:#fff}html[data-theme="light"] .btn.primary:hover{background:#1a7f37;color:#fff;border-color:#1a7f37;box-shadow:none}
html[data-theme="light"] .provider:hover,html[data-theme="light"] .stat-card:hover{translate:none;border-color:var(--line-strong);box-shadow:none}
html[data-theme="light"] .provider .btn{background:transparent;border-color:var(--line);color:#57606a}html[data-theme="light"] .provider-glyph{background:#ddf4ff}
html[data-theme="light"] .switch-row,html[data-theme="light"] .empty{background:var(--panel-soft)}html[data-theme="light"] .target-panel>.stack .switch-row{background:transparent}
html[data-theme="light"] .skill-box{border-color:#d0d7de;background:#f6f8fa}html[data-theme="light"] .skill-box:hover{border-color:#afb8c1;background:#f0f6ff}html[data-theme="light"] .skill-box:has(.skill-check:checked){border-color:rgba(26,127,55,.45);background:#dafbe1;box-shadow:inset 3px 0 #1a7f37}
html[data-theme="light"] .skill-box.restricted:hover{border-color:#d0d7de;background:#f6f8fa}
html[data-theme="light"] .field input,html[data-theme="light"] .field select,html[data-theme="light"] .field input:focus,html[data-theme="light"] .field select:focus{background:#fff}
html[data-theme="light"] .notice{background:#f0f6ff;color:#57606a}html[data-theme="light"] .notice.warn{background:#fff8e5;color:#6b4d0b}
@media(max-width:1050px){.app{padding:24px 24px 64px}.layout{grid-template-columns:188px minmax(0,1fr);gap:24px}.head{gap:18px}.provider{padding:16px}.actions{max-width:270px}}
@media(max-width:900px){.layout{display:block}.nav{display:flex;gap:4px;padding:7px;margin-bottom:24px;overflow:auto;scrollbar-width:none}.nav::-webkit-scrollbar{display:none}.nav::before,.nav::after,.nav-foot{display:none}.nav button{width:auto;min-width:max-content;margin:0;padding:9px 12px}.nav button.active{box-shadow:none}.provider{align-items:flex-start}.provider>div:first-child{flex-basis:auto}.actions{max-width:none;justify-content:flex-start}}
@media(max-width:760px){.app{padding:20px 16px 56px}.mast{gap:18px;margin-bottom:22px;padding-bottom:18px}.mast-actions{width:100%;align-items:center}.mode-shell{width:auto;flex:1}.head{gap:16px;margin-bottom:22px;padding:0 0 18px}.head h1{font-size:23px}.grid{grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}.stat-card{min-height:96px;padding:13px 12px}.stat-code{display:none}.stat{font-size:25px;margin:10px 0}.section-block{margin-top:26px}.section-head{align-items:flex-start;flex-direction:column;gap:6px}.section-head .hint{max-width:none;text-align:left}.provider{padding:16px;flex-direction:column}.provider>div:first-child{width:100%}.actions{width:100%}.toolbar{width:100%}.head .toolbar .btn{flex:1}.card{padding:18px}.form{gap:16px}.target-panel{margin-top:24px}.skill-grid{grid-template-columns:1fr}}
@media(max-width:460px){.app{padding:16px 12px 48px}.brand{font-size:22px}.brand small{font-size:10px}.brand-mark{width:36px;height:36px}.mast-actions{gap:8px}.mode-shell{padding:7px 10px}.head .toolbar{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));width:100%}.head .toolbar .btn:last-child:nth-child(odd){grid-column:1/-1}.grid{gap:8px}.stat-card{min-height:85px;padding:11px 10px}.stat{font-size:23px}.label{font-size:11px}.card{padding:16px 14px}.provider{padding:15px 13px}.provider>div:first-child{grid-template-columns:34px minmax(0,1fr);column-gap:10px}.provider-glyph{width:32px;height:32px}.actions .btn{flex:1;min-width:65px}.status{width:100%;justify-content:flex-start}.meta{white-space:normal;overflow-wrap:anywhere}.state{font-size:11px}}
</style></head><body><main class="app"><header class="mast"><div class="brand-wrap"><span class="brand-mark" aria-hidden="true"></span><div class="brand">AgentRelay<small>Local Provider Nexus · 本机配置中心</small></div></div><div class="mast-actions"><div class="theme-switch" role="group" aria-label="界面主题"><button class="theme-btn active" type="button" data-theme-choice="light" title="浅色 GitHub 主题" aria-label="浅色 GitHub 主题" aria-pressed="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.42 1.42M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.42 1.42"/></svg></button><button class="theme-btn" type="button" data-theme-choice="dark" title="深色科幻主题" aria-label="深色科幻主题" aria-pressed="false"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg></button></div><div class="mode-shell"><span class="mode-dot" aria-hidden="true"></span><span class="mode-copy"><small>RUNTIME STATUS</small><span class="mode" id="mode">离线基础模式</span></span><span class="mode-meta">LOCAL</span></div></div></header><div class="layout"><nav class="nav" aria-label="配置中心导航"><button class="active" data-tab="overview"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M9 22V12h6v10"/></svg><span>总览</span></button><button data-tab="commander"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/></svg><span>Commander</span></button><button data-tab="web"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/></svg><span>线上模型</span></button><button data-tab="local"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><rect x="3" y="4" width="18" height="6" rx="2"/><rect x="3" y="14" width="18" height="6" rx="2"/><path d="M7 7h.01M7 17h.01"/></svg><span>本地模型</span></button><button data-tab="api"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="m8 9-4 3 4 3M16 9l4 3-4 3M14 5l-4 14"/></svg><span>API 模型</span></button><button data-tab="security"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg><span>安全与配置</span></button><div class="nav-foot">ENCRYPTED LOCAL LINK<br>127.0.0.1 · SESSION ACTIVE</div></nav><section>
<div id="overview" class="view active"><div class="head"><div><h1>当前状态</h1><p class="hint">环境检查确认安装链路；Provider 检查确认模型配置和登录状态。</p></div><div class="toolbar"><button class="btn" onclick="checkEnvironment()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.34 5.66"/><path d="M20 4v7h-7"/></svg><span>检查环境</span></button><button class="btn" onclick="initializeFiles()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M12 3v12"/><path d="m7 10 5 5 5-5"/><path d="M5 21h14"/></svg><span>初始化文件</span></button><button class="btn primary" onclick="closeApp()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg><span>完成并关闭</span></button></div></div><div class="grid" id="stats"></div><section class="section-block"><div class="section-head"><div><span class="section-code">PROVIDER MATRIX // LIVE</span><h2>Provider 管理</h2></div><p class="hint">网页模型能否实际自动对话，取决于是否已接入该网站的操作规则。</p></div><div class="stack" id="overview-list"></div><div id="environment" class="check-result"></div></section><div class="card target-panel" id="targets-card"></div></div>
<div id="commander" class="view"><div class="head"><div><h1>Commander</h1><p class="hint">主 Agent 按任务实际需要启动 1 到 5 个隔离子 Agent。</p></div><button class="btn primary" onclick="saveCommander()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M17 21v-8H7v8M7 3v5h8"/></svg><span>保存</span></button></div><div class="card"><div class="form"><div class="field full"><div class="switch-row"><div><label>启用审查官模式</label><small id="commander-note">至少需要一个 API 模型或本地模型。</small></div><label class="switch"><input id="commander-enabled" type="checkbox"><span class="slider"></span></label></div></div><div class="field full"><div class="switch-row"><div><label>可选的系统桌面提醒</label><small>默认关闭。开启后，自动化操作除在当前对话内申请外，还会发送系统桌面提醒。无论开关状态，打开网页或程序、关闭程序、控制鼠标键盘等操作都必须在当前对话中说明并等待审批；关闭提醒不会关闭审批，直接系统鼠标键盘只能前台运行。也可以输入 <code>/agent-approval notify</code> 管理这个开关。</small></div><label class="switch"><input id="notifications-enabled" type="checkbox"><span class="slider"></span></label></div></div><div class="field full"><label>Commander 终端程序</label><select id="terminal-agent" onchange="applyTerminalAgent()"><option value="">手动填写路径</option></select><div style="display:flex;gap:8px;margin-top:2px"><input id="terminal-path" placeholder="codex 或 /路径/codex" style="flex:1 1 auto"><button class="btn" type="button" onclick="pickExecutable()" title="选择本机可执行文件">浏览…</button></div><p class="hint" id="terminal-note">自动列出本机已安装的 codex、claude、pi、opencode、hermes、kimi；也可以手动填写任意路径。</p></div><div class="field"><label>最多可启动的 Agent</label><select id="max-agents"><option value="1">1 个</option><option value="2">2 个</option><option value="3">3 个</option><option value="4">4 个</option><option value="5">5 个</option></select><p class="hint">这是上限；实际数量由主 Agent 按业务自动决定。</p></div></div><div class="notice">配置任意 API 模型或本地模型后，Commander 会自动启用。线上网页模型不参与审查官；API 通过受控入口调用，不把密钥暴露给子 Agent。</div></div></div>
<div id="web" class="view"><div class="head"><div><h1>线上网页模型</h1><p class="hint">登录状态加密保存在本机。DeepSeek 已可自动对话；其他网页先完成配置和登录，接入操作规则后才可自动对话。</p></div><button class="btn primary" onclick="showForm('web')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg><span>新增线上模型</span></button></div><div class="stack" id="web-list"></div><div id="web-form" class="form-slot"></div></div>
<div id="local" class="view"><div class="head"><div><h1>本地模型</h1><p class="hint">这里只配置独立的协作模型，支持 Ollama、LM Studio、vLLM、llama.cpp；不要填写正在驱动 Codex 的主模型或共用同一服务。</p></div><div class="toolbar"><button class="btn" onclick="scanLocal()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M4 7V4h16v3M9 20h6M12 4v16"/></svg><span>扫描本机服务</span></button><button class="btn primary" onclick="showForm('local')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg><span>新增本地模型</span></button></div></div><div id="local-scan" class="notice" style="display:none"></div><div class="stack" id="local-list"></div><div id="local-form" class="form-slot"></div></div>
<div id="api" class="view"><div class="head"><div><h1>API 模型</h1><p class="hint">这里只配置独立的协作模型；密钥不会在页面回显，只加密保存在本机。</p></div><button class="btn primary" onclick="showForm('api')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg><span>新增 API 模型</span></button></div><div class="stack" id="api-list"></div><div id="api-form" class="form-slot"></div><div class="card router-card"><h2>协议路由</h2><p class="hint">消息格式不是 Chat 的 API 模型由内置路由做协议转换（Responses/Anthropic ↔ Chat）。默认端口 15731，与本机 cc-switch 的 15721 错开；被占用时可改。</p><div class="form"><div class="field"><label>路由端口</label><input id="router-port" type="number" min="1024" max="65535" value="15731"></div></div><div class="toolbar"><button class="btn primary" onclick="saveRouter()">保存端口</button></div></div></div>
<div id="security" class="view"><div class="head"><div><h1>安全与配置</h1><p class="hint">Cookie、登录状态和 API Key 均不显示在页面中。</p></div></div><div class="card"><p>统一配置文件：<code id="config-path"></code></p><p>登录状态和配置由本机密钥加密，页面只监听 127.0.0.1。</p><button class="btn primary" onclick="closeApp()">保存并关闭</button></div></div>
</section></div></main><div class="toast" id="toast"></div><script>
const state=__CONFIG__;const $=id=>document.getElementById(id);let loginPoll=null;
const COLLAB_PROVIDER_WARNING='这里配置的是协作模型，不是当前 Codex 主会话的主模型。请不要填写主模型本身，或与它共用同一个服务、endpoint 或 API；否则请求只能排队或串行执行，可能出现超时，也会失去独立复核价值。';
const THEME_KEY='agentrelay-theme';let themeManuallySelected=false;
const prefersReducedMotion=()=>window.matchMedia('(prefers-reduced-motion: reduce)').matches;
function syncThemeControls(theme){document.querySelectorAll('[data-theme-choice]').forEach(button=>{const active=button.dataset.themeChoice===theme;button.classList.toggle('active',active);button.setAttribute('aria-pressed',String(active))})}
function applyTheme(theme,animate=false,persistTheme=true){const next=theme==='light'?'light':'dark';const current=document.documentElement.dataset.theme||'light';if(current===next){syncThemeControls(next);return}const commit=()=>{document.documentElement.dataset.theme=next;syncThemeControls(next);if(persistTheme){themeManuallySelected=true;try{localStorage.setItem(THEME_KEY,next)}catch(_){}}};if(animate&&document.startViewTransition&&!prefersReducedMotion())document.startViewTransition(commit);else commit()}
function initTheme(){try{themeManuallySelected=!!localStorage.getItem(THEME_KEY)}catch(_){}document.querySelectorAll('[data-theme-choice]').forEach(button=>button.onclick=()=>applyTheme(button.dataset.themeChoice,true,true));const saved=document.documentElement.dataset.theme||'light';syncThemeControls(saved);const media=window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)');if(media){const syncSystemTheme=event=>{if(!themeManuallySelected)applyTheme(event.matches?'dark':'light',true,false)};if(media.addEventListener)media.addEventListener('change',syncSystemTheme);else if(media.addListener)media.addListener(syncSystemTheme)}}
function animateView(view){if(!view||prefersReducedMotion()||typeof view.querySelectorAll!=='function')return;const items=[...view.querySelectorAll('.head,.grid > *,.section-head,.stack > *,.notice,.empty')];items.forEach((element,index)=>{if(typeof element.animate!=='function')return;element.animate([{opacity:.18,transform:'translateY(11px)'},{opacity:1,transform:'translateY(0)'}],{duration:440,delay:Math.min(index*34,238),easing:'cubic-bezier(.16,.8,.24,1)',fill:'backwards'})})}
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function toast(message){$('toast').textContent=message;$('toast').classList.add('show');setTimeout(()=>$('toast').classList.remove('show'),3300)}
async function api(path,options={}){const response=await fetch(path,{headers:{'Content-Type':'application/json'},...options});const data=await response.json();if(!response.ok)throw Error(data.error||'请求失败');return data}
function titleStem(alias){const known={deepseek:'DeepSeek',qianwen:'Qianwen',kimi:'Kimi'};const clean=String(alias||'Model').trim().replace(/-web$/i,'');return clean.split(/[-_\s]+/).filter(Boolean).map(x=>known[x.toLowerCase()]||x.charAt(0).toUpperCase()+x.slice(1)).join('')||'Model'}
function autoTitles(alias){const root='AgentRelay-'+titleStem(alias);return {flash:root+'-Flash',expert:root+'-Expert',hybrid:root}}
function providers(kind){return state[kind+'_providers']||[]}
function available(){return providers('api').some(p=>p.enabled!==false)||providers('local').some(p=>p.enabled!==false)}
function providerStatus(kind,p){const fmtMap={chat:'Chat',responses:'Responses',anthropic:'Anthropic Messages'};const limit=` · 并发 ${p.max_concurrency||(kind==='api'?10:1)} · 排队 ${p.queue_timeout||30} 秒`;if(kind==='web'){const modes=' · 模式：'+modeSummary(p);if((state.web_assist||{}).enabled!==true)return '<span class="wait">Beta 网页测试协助已关闭</span>：不会自动调用或参与默认路由'+modes+limit;if(p.adapter==='deepseek')return '<b>Beta · DeepSeek 已接通</b>：仅作最后辅助'+modes+limit;if(p.adapter==='generic')return '<b>Beta · 通用兜底适配器</b>：仅作最后辅助，网站操作稳定性需要实测'+modes+limit;return '<span class="wait">已保存网页登录配置</span>：目前还不能自动操作这个网站的对话页面'+modes+limit}if(kind==='local')return '<b>协作模型</b>：本地执行任务按 API → 本地路由'+limit;return `<b>协作模型 · 消息格式 ${fmtMap[p.format]||'Chat'}</b>${limit}`}
function card(kind,p,actions=true){const checkLabel=kind==='web'?'就绪检查':'测试';const dot=p.enabled!==false?'<span class="dot on"></span>':'<span class="dot off"></span>';const status=p.enabled!==false?'启用':'已停用';const glyph=kind==='web'?'W':kind==='local'?'L':'A';return `<article class="card provider provider-${kind}"><div><span class="provider-glyph" aria-hidden="true">${glyph}</span><div class="ptitle"><strong>${esc(p.name||p.id)}</strong>${p.id===state.default_provider?'<span class="stag def">默认</span>':''}</div><div class="meta">${esc(p.id)} · ${esc(p.base_url||p.endpoint||'')}</div><div class="state">${providerStatus(kind,p)}</div></div>${actions?`<div class="actions"><span class="status">${dot}${status}</span><button class="btn" onclick="testProvider('${kind}','${esc(p.id)}')">${checkLabel}</button><button class="btn" onclick="showForm('${kind}','${esc(p.id)}')">编辑</button><button class="btn" onclick="toggleProvider('${kind}','${esc(p.id)}')">${p.enabled!==false?'停用':'启用'}</button>${kind==='web'?`<button class="btn" onclick="setDefault('${esc(p.id)}')">设为默认</button>`:''}<button class="btn danger" onclick="deleteProvider('${kind}','${esc(p.id)}')">删除</button></div>`:`<div class="actions"><span class="status">${dot}${status}</span></div>`}</article>`}
function render(){const c=state.commander||{};const notificationsOn=(state.notifications||{}).enabled===true;if($('notifications-enabled'))$('notifications-enabled').checked=notificationsOn;$('mode').textContent=c.enabled?'Commander 已启用':'离线基础模式';$('config-path').textContent=state.config_path||'本机加密目录';const ok=available();$('commander-enabled').checked=!!c.enabled;$('commander-enabled').disabled=!ok;$('commander-note').textContent=ok?'已检测到 API 或本地模型，默认启用；可手动关闭。':'尚未配置 API 或本地模型，暂时无法开启。';$('terminal-path').value=c.terminal_path||c.terminal||'codex';renderTerminalAgents();$('max-agents').value=c.max_agents||5;if($('router-port'))$('router-port').value=(state.api_router||{}).port||15731;const types=[['线上模型','WEB NODES',providers('web').length],['本地模型','LOCAL NODES',providers('local').length],['API 模型','API LINKS',providers('api').length]];$('stats').innerHTML=types.map(([name,code,count],i)=>`<article class="card stat-card"><div class="stat-top"><span class="label">${name}</span><span class="stat-code">0${i+1} / ${code}</span></div><div class="stat">${String(count).padStart(2,'0')}</div><div class="stat-track"><i style="width:${count?Math.min(100,28+count*24):8}%"></i></div></article>`).join('');const list=[['web',providers('web')],['local',providers('local')],['api',providers('api')]].flatMap(([kind,items])=>items.map(p=>card(kind,p,false)));$('overview-list').innerHTML=list.join('')||'<div class="empty">还没有 Provider，离线基础能力仍可使用。</div>';['web','local','api'].forEach(kind=>$(kind+'-list').innerHTML=providers(kind).map(p=>card(kind,p)).join('')||'<div class="empty">暂无配置。</div>');renderTargets();stagger()}
function stagger(){document.querySelectorAll('.stack').forEach(stack=>{[...stack.children].forEach((el,i)=>{if(el.classList&&el.classList.contains('card'))el.style.animationDelay=Math.min(i*55,440)+'ms'})})}
function renderTargets(){
  const card=$('targets-card');
  if(!card)return;
  const saved=Array.isArray(state.install_targets)?state.install_targets:[];
  const rows=Object.values(state.agents||{}).map(a=>{
    const checked=saved.includes(a.id)?'checked':'';
    const cli=a.detected?'<span class="stag on">本机已装</span>':'<span class="stag off">本机未装</span>';
    const relay=a.relay_installed?'<span class="stag on">已接入 AgentRelay</span>':'<span class="stag off">未接入</span>';
    return `<div class="switch-row"><div><label>${esc(a.label)}</label><small>${esc(a.level_note)}</small><div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap">${cli}${relay}</div></div><label class="switch"><input type="checkbox" class="target-box" value="${esc(a.id)}" ${checked}><span class="slider"></span></label></div>`
  }).join('');
  const unsupported=(state.unsupported_agents||[]).map(a=>`<div class="notice warn">${esc(a.label)}：${esc(a.reason)}</div>`).join('');
  const catalog=state.skill_catalog||{};
  const selectedSkills=Array.isArray(state.install_skills)?state.install_skills:(catalog.defaults||[]);
  const skillRows=(catalog.skills||[]).map(s=>{
    const installable=s.installable!==false;
    const checked=installable&&selectedSkills.includes(s.id)?'checked':'';
    const disabled=installable?'':'disabled';
    const hosts=Array.isArray(s.installed_in)?s.installed_in:[];
    const official=s.install_method==='official-download';
    const origin=official?(hosts.length?'Anthropic 官方下载 · 本机 '+hosts.join('/')+' 已存在':'Anthropic 官方下载'):s.source_type==='installed'?(hosts.length?'本机 '+hosts.join('/'):'本机'):(s.source_label||'内置');
    const version=s.version?' · v'+s.version:'';
    const officialBadge=official?'<span class="stag on">官方下载</span>':'';
    const restriction=installable?'':`<span class="stag off">不可复制</span>`;
    const note=s.restriction?`<span>${esc(s.restriction)}</span>`:'';
    return `<label class="skill-box${installable?'':' restricted'}"><input class="skill-check" type="checkbox" value="${esc(s.id)}" ${checked} ${disabled}><span class="skill-copy"><strong>${esc(s.name)}</strong>${officialBadge}<small>${esc(s.id)}${esc(version)} · ${esc(origin)}</small><span>${esc(s.description)}</span>${restriction}${note}</span></label>`
  }).join('');
  const source=catalog.source||{};
  const revision=String(source.commit||'').slice(0,12);
  const officialSource=(catalog.official_sources||[])[0]||{};
  const officialRevision=String(officialSource.commit||'').slice(0,12);
  const officialMeta=officialRevision?officialSource.repository+' @ '+officialRevision:'';
  const skillMeta=[catalog.license,catalog.name,revision?source.repository+' @ '+revision:source.repository,officialMeta].filter(Boolean).map(esc).join(' · ');
  const restricted=Number(catalog.restricted_count||0);
  const officialCount=Number(catalog.official_download_count||0);
  const officialText=officialCount?`；${officialCount} 个 Anthropic 官方 Skill 从固定提交分别下载到每个选中的 Agent，不复制本机副本`:'' ;
  const restrictionText=restricted?`；另有 ${restricted} 个非官方 Skill 的许可证明确禁止复制，已显示但不可勾选`:'';
  card.innerHTML=`<div class="section-head"><div><span class="section-code">AGENT BRIDGE // INSTALL</span><h2>安装目标 Agent</h2></div></div><p class="hint">开关 = 是否启用该 Agent 的 AgentRelay 接入；点击“应用并验证”后按勾选安装或卸载。<br>“本机已装”指检测到你电脑上装有该 Agent 的命令行工具；“已接入 AgentRelay”指 Skill 和 Hook 已装进它——两者含义不同，别混淆。取消勾选并应用会备份后卸载 AgentRelay 自己的接入，不影响其他配置。Hook 非常驻；可选 daemon 负责周期监控和 Provider 租约状态汇总，关闭本页面不影响 Hook 或 daemon。</p><div class="stack" style="margin-top:12px">${rows}</div><section class="skill-catalog"><div class="section-head skill-head"><div><span class="section-code">DEVELOPMENT SKILLS // LOCAL + TRUSTED SOURCES</span><h2>开发 Skills</h2></div><p class="hint">自动发现 ${esc(String(catalog.installed_count||0))} 个本机已安装 Skill，默认勾选其中 ${esc(String(catalog.selectable_installed_count||0))} 个许可证明确的项目；内置 Vue.js 与 AgentRelay Browser Skill 直接随安装包提供，并由每个选中的 Agent 分别安装${officialText}${restrictionText}。许可证允许的本机项目会保留完整目录和原许可证。</p></div><div class="skill-grid">${skillRows||'<div class="empty">当前没有可选 Skill。</div>'}</div><p class="skill-meta">${skillMeta}</p></section>${unsupported}<div class="toolbar" style="margin-top:14px"><button class="btn primary" onclick="applyTargets()">应用并验证</button></div><div id="target-results" class="check-result"></div>`
}
async function applyTargets(){const button=event&&event.currentTarget;await withBusy(button,async()=>{const boxes=[...document.querySelectorAll('.target-box:checked')];const targets=boxes.map(x=>x.value);const skillIds=[...document.querySelectorAll('.skill-check:checked')].map(x=>x.value);const box=$('target-results');box.innerHTML='正在按勾选安装或卸载并验证，请稍候…';try{const data=await api('/api/targets',{method:'POST',body:JSON.stringify({targets,skills:skillIds})});Object.assign(state,data.config);const sections=Object.entries(data.results||{}).map(([id,checks])=>`<strong>${esc((state.agents[id]||{}).label||id)}</strong><br>`+checks.map(c=>`${c.ok?'✓':'!'} ${esc(c.name)}：${esc(c.detail)}${c.ok?'':'（'+esc(c.reason||'')+'）'}`).join('<br>')).join('<br><br>');const errors=Object.entries(data.errors||{});box.innerHTML=sections+(errors.length?'<br><br><strong>失败目标</strong><br>'+errors.map(([k,v])=>`! ${esc(k)}：${esc(v)}`).join('<br>'):'');toast(errors.length?'部分目标失败，请查看详情':'已按勾选同步接入状态')}catch(error){box.innerHTML='';toast(error.message)}},'应用中…')}
document.querySelectorAll('[data-tab]').forEach(button=>button.onclick=()=>{const view=$(button.dataset.tab);if(!view)return;document.querySelectorAll('.view').forEach(el=>el.classList.remove('active'));document.querySelectorAll('.nav [data-tab]').forEach(el=>el.classList.remove('active'));document.querySelectorAll(`.nav [data-tab="${button.dataset.tab}"]`).forEach(button=>button.classList.add('active'));view.classList.add('active');requestAnimationFrame(()=>animateView(view))});
function showMessageProbe(){document.querySelector('.nav [data-tab="overview"]').click();requestAnimationFrame(()=>{const target=$('message-probe');if(target)target.scrollIntoView({block:'start'})})}
function switchRow(id,title,detail,checked,wrapId){return `<div class="switch-row"${wrapId?' id="'+wrapId+'"':''}><div><label>${title}</label><small>${detail}</small></div><label class="switch"><input id="${id}" type="checkbox" ${checked?'checked':''} onchange="updateModes()"><span class="slider"></span></label></div>`}
function modeSummary(p){const c=p.conversation||{};const modes=Array.isArray(c.modes)&&c.modes.length?c.modes:['hybrid'];const names={flash:'极速',expert:'专家',hybrid:'混合'};const list=modes.map(m=>names[m]||m).join(' + ');const pics=(c.images&&Object.keys(c.images).some(k=>c.images[k]))?' · 可识图':'';return list+pics}
function collectConversation(){const modes=[];['hybrid','flash','expert'].forEach(m=>{const box=$('f-'+m);if(box&&box.checked)modes.push(m)});if(!modes.length)modes.push('hybrid');const images={};modes.forEach(m=>{const box=$('f-img-'+m);images[m]=!!(box&&box.checked)});return {modes,images,create_if_missing:true,titles:{flash:$('f-flash-title').value.trim(),expert:$('f-expert-title').value.trim(),hybrid:$('f-hybrid-title').value.trim()}}}
function updateModes(){const hybrid=$('f-hybrid'),flash=$('f-flash'),expert=$('f-expert');if(!hybrid||!flash||!expert)return;if(hybrid.checked){flash.checked=false;expert.checked=false}flash.disabled=hybrid.checked;expert.disabled=hybrid.checked;[['hybrid','f-img-hybrid','field-hybrid-title'],['flash','f-img-flash','field-flash-title'],['expert','f-img-expert','field-expert-title']].forEach(([mode,imgId,titleId])=>{const on=mode==='hybrid'?hybrid.checked:$('f-'+mode).checked;const box=$(imgId);if(box&&box.closest('.switch-row'))box.closest('.switch-row').style.display=on?'flex':'none';const field=$(titleId);if(field)field.style.display=on?'flex':'none'});const warn=$('mode-warning');if(warn)warn.style.display=(hybrid.checked||flash.checked||expert.checked)?'none':'block'}
function setAutoTitles(){const titles=autoTitles($('f-id').value);[['flash','f-flash-title'],['expert','f-expert-title'],['hybrid','f-hybrid-title']].forEach(([mode,id])=>{const field=$(id);if(field&&(field.dataset.auto==='true'||!field.value)){field.value=titles[mode];field.dataset.auto='true'}})}
function titleEdited(id){$(id).dataset.auto='false'}
function limitFields(kind,p){const maxDefault=kind==='api'?10:1;return `<div class="field"><label>最大并发数</label><input id="f-max-concurrency" type="number" min="1" max="100" value="${p.max_concurrency||maxDefault}"><p class="hint">所有 Agent 共享这个上限；网页 Provider 每个编号会话占一个名额。</p></div><div class="field"><label>排队超时（秒）</label><input id="f-queue-timeout" type="number" min="1" max="3600" value="${p.queue_timeout||30}"><p class="hint">满载时先排队。等待超过这个时间会明确报错，不会静默改成网页执行。</p></div><div class="field"><label>租约回收（秒）</label><input id="f-lease-ttl" type="number" min="10" max="3600" value="${p.lease_ttl||90}"><p class="hint">进程异常退出后，超过这个时间会自动回收它占用的名额。</p></div>`}
function showForm(kind,id=''){const p=providers(kind).find(x=>x.id===id)||{};const c=p.conversation||{};const modes=Array.isArray(c.modes)&&c.modes.length?c.modes:(c.supports_hybrid?['hybrid']:[c.supports_flash?'flash':null,c.supports_expert?'expert':null].filter(Boolean));const enabled=modes.length?modes:['hybrid'];const images=c.images||{};const automatic=mode=>!id||!c.titles||!c.titles[mode]||c.titles[mode]===names[mode]||c.titles[mode]===autoTitles('deepseek-web')[mode];const newItem=!id;const names=autoTitles(p.id);let html='';if(kind==='web'){html=`<div class="card"><h2>${id?'编辑':'新增'}线上模型</h2><div class="form"><div class="field"><label>别名</label><input id="f-id" value="${esc(p.id)}" placeholder="qianwen" oninput="setAutoTitles()"></div><div class="field"><label>显示名称</label><input id="f-name" value="${esc(p.name)}" placeholder="千问线上"></div><div class="field full"><label>对话页面网址</label><input id="f-url" value="${esc(p.base_url||p.url)}" placeholder="https://www.qianwen.com/"></div>${limitFields('web',p)}<div class="field full">${switchRow('f-hybrid','混合模式','极速和专家合并成一套会话；没有极速/专家区分的网站选这个',enabled.includes('hybrid'))}${switchRow('f-flash','极速模式','单独使用极速会话',enabled.includes('flash'))}${switchRow('f-expert','专家模式','单独使用专家会话',enabled.includes('expert'))}<div class="notice warn" id="mode-warning" style="display:none">至少要启用一种模式；保存时会按混合模式处理。</div></div><div class="field full" style="gap:8px">${switchRow('f-img-hybrid','混合模式支持图片','这个网站能不能用混合会话发图片',images.hybrid===true,'row-img-hybrid')}${switchRow('f-img-flash','极速模式支持图片','极速会话能不能发图片',images.flash===true,'row-img-flash')}${switchRow('f-img-expert','专家模式支持图片','专家会话能不能发图片',images.expert===true,'row-img-expert')}</div><div class="field" id="field-hybrid-title"><label>混合会话名称</label><input id="f-hybrid-title" data-auto="${automatic('hybrid')?'true':'false'}" oninput="titleEdited('f-hybrid-title')" value="${esc(c.titles?.hybrid||names.hybrid)}"></div><div class="field" id="field-flash-title"><label>极速会话名称</label><input id="f-flash-title" data-auto="${automatic('flash')?'true':'false'}" oninput="titleEdited('f-flash-title')" value="${esc(c.titles?.flash||names.flash)}"></div><div class="field" id="field-expert-title"><label>专家会话名称</label><input id="f-expert-title" data-auto="${automatic('expert')?'true':'false'}" oninput="titleEdited('f-expert-title')" value="${esc(c.titles?.expert||names.expert)}"></div></div><div class="notice">实际运行使用 AgentRelay-DeepSeek-1、-2、-3 这类编号会话；不同业务流程不会复用彼此的网页历史。没有空闲且未到上限时才创建新会话。</div><div class="toolbar"><button class="btn" onclick="startWebLogin()">打开网页登录</button><button class="btn primary" onclick="saveProvider('web')">保存配置</button><button class="btn" onclick="$('web-form').innerHTML=''">取消</button></div><div class="login-state" id="login-state"></div></div>`}else if(kind==='local'){html=`<div class="card"><h2>${id?'编辑':'新增'}本地模型</h2><div class="form"><div class="field"><label>别名</label><input id="f-id" value="${esc(p.id)}" placeholder="llama-local"></div><div class="field"><label>显示名称</label><input id="f-name" value="${esc(p.name)}" placeholder="我的 llama.cpp"></div><div class="field full"><label>接口地址</label><input id="f-endpoint" value="${esc(p.endpoint)}" placeholder="http://127.0.0.1:8080/v1"></div><div class="field"><label>模型名称</label><input id="f-model" value="${esc(p.model)}" placeholder="模型名称"></div>${limitFields('local',p)}</div><div class="notice warn"><strong>仅填写协作模型</strong><br>${COLLAB_PROVIDER_WARNING}</div><div class="toolbar"><button class="btn primary" onclick="saveProvider('local')">保存配置</button><button class="btn" onclick="$('local-form').innerHTML=''">取消</button></div></div>`}else{html=`<div class="card"><h2>${id?'编辑':'新增'}API 模型</h2><div class="form"><div class="field"><label>别名</label><input id="f-id" value="${esc(p.id)}" placeholder="my-api"></div><div class="field"><label>显示名称</label><input id="f-name" value="${esc(p.name)}" placeholder="我的 API 模型"></div><div class="field full"><label>API 地址</label><input id="f-endpoint" value="${esc(p.endpoint)}" placeholder="https://api.example/v1"></div><div class="field"><label>模型名称</label><input id="f-model" value="${esc(p.model)}" placeholder="模型名称"><p class="hint">填好地址和密钥后可以先“获取模型”再选。</p></div><div class="field"><label>从接口获取的模型</label><select id="f-model-select" onchange="pickFetchedModel()" disabled><option value="">先点击下方“获取模型”</option></select></div><div class="field"><label>请求类型</label><select id="f-type"><option value="openai-compatible">OpenAI 兼容聊天</option><option value="custom-compatible">自定义兼容接口</option></select></div><div class="field"><label>消息格式</label><select id="f-format"><option value="chat">OpenAI Chat（直连，无需路由）</option><option value="responses">OpenAI Responses（原生）</option><option value="anthropic">Anthropic Messages（走本地路由）</option></select></div><div class="field full"><label>API Key${id?'（已保存，留空即保留）':''}</label><div style="display:flex;gap:8px"><input id="f-key" type="password" placeholder="${id?'•••••••• 已保存，留空则保留原密钥':'粘贴你的 API Key'}" style="flex:1 1 auto" autocomplete="off"><button class="btn" id="f-key-eye" type="button" onclick="toggleKey()" aria-pressed="false" aria-label="显示密钥" title="显示或隐藏密钥"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/></svg></button></div></div>${limitFields('api',p)}</div><div class="notice warn"><strong>仅填写协作模型</strong><br>${COLLAB_PROVIDER_WARNING}</div><div class="notice">非 Chat 格式由 AgentRelay 内置协议路由自动转换（默认 127.0.0.1:15731，与本机 cc-switch 的 15721 错开），端口可在 API 页底部"协议路由"卡片修改。</div><div class="toolbar"><button class="btn" id="f-fetch-models" onclick="fetchModels()">获取模型</button><button class="btn" id="f-test-api" onclick="testApiForm()">测试接口</button><button class="btn primary" onclick="saveProvider('api')">保存配置</button><button class="btn" onclick="$('api-form').innerHTML=''">取消</button></div></div>`}$((kind)+'-form').innerHTML=html;if(kind==='web'){setAutoTitles();updateModes()}if(kind==='api'){if(p.request_type)$('f-type').value=p.request_type;if(p.format)$('f-format').value=p.format}}
async function saveProvider(kind){try{const p={id:$('f-id').value.trim(),name:$('f-name').value.trim(),enabled:true,max_concurrency:Number($('f-max-concurrency').value)||(kind==='api'?10:1),queue_timeout:Number($('f-queue-timeout').value)||30,lease_ttl:Number($('f-lease-ttl').value)||90};if(kind==='web'){p.base_url=$('f-url').value.trim();p.conversation=collectConversation()}else{p.endpoint=$('f-endpoint').value.trim();p.model=$('f-model').value.trim()}if(kind==='api'){p.api_key=$('f-key').value;p.request_type=$('f-type').value;p.format=$('f-format').value}const data=await api('/api/providers',{method:'POST',body:JSON.stringify({kind,provider:p})});Object.assign(state,data.config);$(kind+'-form').innerHTML='';render();toast('配置已加密保存')}catch(error){toast(error.message)}}
async function startWebLogin(){try{const p={id:$('f-id').value.trim(),name:$('f-name').value.trim(),base_url:$('f-url').value.trim(),conversation:collectConversation(),max_concurrency:Number($('f-max-concurrency').value)||1,queue_timeout:Number($('f-queue-timeout').value)||30,lease_ttl:Number($('f-lease-ttl').value)||90};const data=await api('/api/login',{method:'POST',body:JSON.stringify({provider:p})});Object.assign(state,data.config);$('login-state').textContent='浏览器已打开。登录完成后关闭这个对话标签页，页面会自动提示已保存。';watchLogin(p.id);toast('网页登录窗口已打开')}catch(error){toast(error.message)}}
function watchLogin(id){clearInterval(loginPoll);loginPoll=setInterval(async()=>{try{const data=await api('/api/login-status?id='+encodeURIComponent(id));const node=$('login-state');if(data.saved){clearInterval(loginPoll);if(node){node.textContent='登录状态已加密保存，可以继续配置或关闭页面。';node.classList.add('ok')}toast('登录状态已保存')}else if(node)node.textContent='正在等待你登录并关闭对话标签页…'}catch(_){clearInterval(loginPoll)}},1800)}
async function saveCommander(){try{const enabled=$('commander-enabled').checked;const data=await api('/api/settings',{method:'POST',body:JSON.stringify({commander:{enabled,manual_disabled:!enabled,terminal_path:$('terminal-path').value.trim(),max_agents:Number($('max-agents').value)||5},notifications:{enabled:$('notifications-enabled').checked}})});Object.assign(state,data.config);render();toast('Commander 配置已保存')}catch(error){toast(error.message)}}
async function saveRouter(){try{const data=await api('/api/settings',{method:'POST',body:JSON.stringify({api_router:{port:Number($('router-port').value)||15731}})});Object.assign(state,data.config);render();toast('路由端口已保存')}catch(error){toast(error.message)}}
function renderTerminalAgents(){
  const select=$('terminal-agent');
  if(!select)return;
  const items=Array.isArray(state.executables)?state.executables:[];
  const current=($('terminal-path')||{}).value||'';
  select.innerHTML='<option value="">手动填写路径</option>'+items.map(item=>{
    const state_=item.ok?'':'（未找到）';
    return `<option value="${esc(item.agent)}" data-path="${esc(item.path||'')}">${esc(item.label)}${state_}</option>`;
  }).join('');
  const match=items.find(item=>item.path&&item.path===current)||items.find(item=>item.agent===current);
  select.value=match?match.agent:'';
  const note=$('terminal-note');
  if(note){
    const found=items.filter(item=>item.ok);
    note.textContent=found.length?`本机已找到 ${found.map(item=>item.label).join('、')}；选择后会填入真实路径，也可以手动填写。`:'没有自动检测到命令行 Agent；请手动填写路径。';
  }
}
function applyTerminalAgent(){
  const select=$('terminal-agent');
  if(!select||!select.value)return;
  const option=select.options[select.selectedIndex];
  const path=option.dataset.path||'';
  $('terminal-path').value=path||select.value;
  toast(path?'已填入：'+path:'未找到该程序，请手动填写路径');
}
async function pickExecutable(){
  const button=document.querySelector('#commander .field.full button');
  await withBusy(button,async()=>{
    try{
      const data=await api('/api/pick-executable',{method:'POST',body:JSON.stringify({initial:$('terminal-path').value.trim()})});
      if(data.path){$('terminal-path').value=data.path;toast('已选择：'+data.path)}
      else if(data.message)toast(data.message);
    }catch(error){toast(error.message)}
  },'打开中…');
}
async function toggleProvider(kind,id){try{const data=await api('/api/providers/action',{method:'POST',body:JSON.stringify({kind,id,action:'toggle'})});Object.assign(state,data.config);render()}catch(error){toast(error.message)}}async function setDefault(id){try{const data=await api('/api/providers/action',{method:'POST',body:JSON.stringify({kind:'web',id,action:'default'})});Object.assign(state,data.config);render();toast('默认网页模型已更新')}catch(error){toast(error.message)}}async function deleteProvider(kind,id){if(!confirm('确定删除这个 Provider？'))return;try{const data=await api('/api/providers?kind='+kind+'&id='+encodeURIComponent(id),{method:'DELETE'});Object.assign(state,data.config);render()}catch(error){toast(error.message)}}
async function testProvider(kind,id){const button=event&&event.currentTarget;await withBusy(button,async()=>{try{const data=await api('/api/test',{method:'POST',body:JSON.stringify({kind,id})});toast(data.message)}catch(error){toast(error.message)}},'测试中…')}
async function testApiForm(){
  const button=$('f-test-api');
  await withBusy(button,async()=>{
    try{
      const data=await api('/api/test',{method:'POST',body:JSON.stringify({kind:'api',endpoint:$('f-endpoint').value,model:$('f-model').value,api_key:$('f-key').value,format:($('f-format')||{}).value||'chat'})});
      toast(data.message);
    }catch(error){toast(error.message)}
  },'测试中…');
}
async function fetchModels(){
  const button=$('f-fetch-models');
  const endpoint=($('f-endpoint').value||'').trim();
  if(!endpoint){toast('请先填写 API 地址');return}
  await withBusy(button,async()=>{
    try{
      const data=await api('/api/models',{method:'POST',body:JSON.stringify({endpoint,api_key:$('f-key').value,format:($('f-format')||{}).value||'chat'})});
      const select=$('f-model-select');
      if(data.models&&data.models.length){
        if(select){
          select.innerHTML='<option value="">选择已获取的模型</option>'+data.models.map(model=>`<option value="${esc(model)}">${esc(model)}</option>`).join('');
          select.disabled=false;
        }
        toast(`获取到 ${data.models.length} 个模型`);
      }else{
        toast(data.message||'该接口没有返回模型列表，请手动填写模型名称');
      }
    }catch(error){toast(error.message)}
  },'获取中…');
}
function pickFetchedModel(){
  const select=$('f-model-select');
  if(!select||!select.value)return;
  $('f-model').value=select.value;
  toast('已选择模型：'+select.value);
}
function toggleKey(){
  const input=$('f-key');
  const button=$('f-key-eye');
  if(!input)return;
  const reveal=input.type==='password';
  input.type=reveal?'text':'password';
  if(button){
    button.setAttribute('aria-pressed',String(reveal));
    button.setAttribute('aria-label',reveal?'隐藏密钥':'显示密钥');
  }
}
async function scanLocal(){const button=event&&event.currentTarget;await withBusy(button,async()=>{try{const data=await api('/api/scan-local');const box=$('local-scan');box.style.display='block';box.innerHTML=data.found.length?'检测到本地服务：'+data.found.map(x=>`<button class="btn" onclick="useLocal('${esc(x.endpoint)}','${esc(x.models[0]||'')}')">${esc(x.name)} · ${esc(x.endpoint)} · ${esc(x.models.join('、')||'未返回模型')}</button>`).join(' '):'没有发现 Ollama、LM Studio、vLLM 或 llama.cpp。llama.cpp 默认常见端口为 8080；请确认它启动了 OpenAI 兼容服务器（/v1/models）。';toast(data.found.length?'扫描完成':'未发现兼容本地服务')}catch(error){toast(error.message)}},'扫描中…')}function useLocal(endpoint,model){showForm('local');$('f-endpoint').value=endpoint;$('f-model').value=model}
async function checkEnvironment(){const button=event&&event.currentTarget;await withBusy(button,async()=>{try{const data=await api('/api/environment');const fail=data.checks.filter(x=>!x.ok);$('environment').innerHTML='<strong>环境检查检查的是安装链路，不检查模型登录。</strong><br>'+data.checks.map(x=>`${x.ok?'✓':'!'} ${esc(x.name)}：${esc(x.detail)}（${esc(x.reason)}）`).join('<br>');toast(fail.length?'未找到：'+fail.map(x=>x.name).join('、'):'环境检查通过')}catch(error){toast(error.message)}},'检查中…')}async function initializeFiles(){try{const data=await api('/api/initialize',{method:'POST'});toast(data.message)}catch(error){toast(error.message)}}async function closeApp(){try{await api('/api/close',{method:'POST'});document.body.innerHTML='<main class="app"><div class="card"><h1>配置已完成</h1><p>本地配置服务已关闭，可以安全关闭这个页面。</p></div></main>'}catch(error){toast(error.message)}}initTheme();render();
</script></body></html>"""
    page = _apply_message_probe_ui(_apply_fusion_ui(page))
    page = _apply_voice_ui(page)
    page = _apply_guided_install_ui(page)
    page = config_web_components.inject(page, _replace_once)
    return page.replace("__CONFIG__", state)
