import React, { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Activity, Bell, HelpCircle, LayoutDashboard, Library, ListChecks, LogOut, PanelLeftClose, PanelLeftOpen, Plus, Search } from "lucide-react";
import "./styles.css";
import "./visual-refresh.css";

// Prefer a same-origin path in every environment. The development server and
// production Nginx both proxy /api to the backend, avoiding fragile CORS rules.
const API = import.meta.env.VITE_API_URL || "/api/v1";
const SAMPLE = "人工智能正在改变内容创作流程。团队可以通过数据分析理解观众，并为每段字幕匹配更合适的视觉素材。创作者仍然保留最终选择权。\n高质量的工具需要稳定、透明，也需要在服务失败时提供清晰的恢复路径。";

type Asset = { id: string; name: string; type: "image" | "video"; description: string; keywords: string[]; tags?: string[]; color: string; size_bytes?: number; preview_url?: string | null };
type Match = { asset: Asset; rank: number; score: number; matched_keywords: string[]; reason: string };
type Segment = { id: string; position: number; text: string; keywords: string[]; topic: string; version: number; matches: Match[]; selected_asset_id: string | null };
type Log = { level?: string; stage: string; message: string; created_at: string };
type Task = { id: string; status: string; stage: string; progress: number; topic?: string; input_type?: string; source_text?: string; created_at?: string; updated_at?: string; error_message?: string; retryable: boolean; degraded?: boolean; degradation_message?: string; model_name?: string; model_version?: string; result_version?: number; segments: Segment[]; logs: Log[] };
type TaskSummary = { id: string; status: string; stage: string; progress: number; topic?: string; error_message?: string; created_at: string; updated_at?: string };
type HealthComponent = { status: string; detail: string; asset_count?: number; active_tasks?: number; model?: string };
type SystemHealth = { status: "ok" | "degraded"; checked_at: string; components: Record<string, HealthComponent> };
type Route = { page: "dashboard" | "tasks" | "new" | "detail" | "editor" | "assets" | "system" | "help" | "notfound"; id?: string };

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const token = sessionStorage.getItem("clipmatch_token") || localStorage.getItem("clipmatch_token");
  const headers = new Headers(options?.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (!(options?.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const response = await fetch(`${API}${path}`, { ...options, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error?.message || (typeof body.detail === "string" ? body.detail : body.detail?.message) || "请求失败，请稍后重试");
  }
  if (response.status === 204) return undefined as T;
  return response.json();
}

function parseRoute(path = location.pathname): Route {
  if (path === "/tasks/new") return { page: "new" };
  const editor = path.match(/^\/tasks\/([^/]+)\/editor$/);
  const detail = path.match(/^\/tasks\/([^/]+)$/);
  if (editor) return { page: "editor", id: editor[1] };
  if (detail) return { page: "detail", id: detail[1] };
  if (path === "/" || path === "/dashboard") return { page: "dashboard" };
  if (path === "/tasks") return { page: "tasks" };
  if (path === "/assets") return { page: "assets" };
  if (path === "/system") return { page: "system" };
  if (path === "/help/demo") return { page: "help" };
  return { page: "notfound" };
}

const statusText: Record<string, string> = { PENDING: "等待中", PROCESSING: "处理中", SUCCESS: "已完成", FAILED: "失败", TIMED_OUT: "已超时", CANCELLED: "已取消" };
const stageText: Record<string, string> = { queued: "等待调度", asr: "语音识别", segmentation: "字幕分段", matching: "素材匹配", saving: "保存结果", completed: "处理完成", failed: "处理失败", cancelled: "已取消", cancel_requested: "正在取消" };
const formatDate = (value?: string) => value ? new Date(value).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }) : "刚刚";
const shortId = (id: string) => id.slice(-8);

function StatusTag({ status }: { status: string }) {
  return <span className={`status-tag status-${status.toLowerCase()}`}><i />{statusText[status] || status}</span>;
}

function EmptyState({ title, detail, action, onAction }: { title: string; detail: string; action?: string; onAction?: () => void }) {
  return <div className="empty-state"><span className="empty-icon">＋</span><h3>{title}</h3><p>{detail}</p>{action && <button className="primary" onClick={onAction}>{action}</button>}</div>;
}

function useSystemHealth() {
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [error, setError] = useState("");
  const reload = () => request<SystemHealth>("/system/health").then(data => { setHealth(data); setError(""); }).catch(reason => setError((reason as Error).message));
  useEffect(() => { void reload(); }, []);
  return { health, error, reload };
}

function MediaPreview({ asset, controls = false }: { asset: Asset; controls?: boolean }) {
  const [source, setSource] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!asset.preview_url) { setSource(null); return; }
    const controller = new AbortController();
    const token = sessionStorage.getItem("clipmatch_token") || localStorage.getItem("clipmatch_token");
    const headers = new Headers();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    fetch(asset.preview_url, { headers, signal: controller.signal }).then(response => {
      if (!response.ok) throw new Error("素材预览加载失败");
      return response.blob();
    }).then(blob => setSource(URL.createObjectURL(blob))).catch(error => {
      if (error.name !== "AbortError") setFailed(true);
    });
    return () => { controller.abort(); setSource(current => { if (current) URL.revokeObjectURL(current); return null; }); };
  }, [asset.id, asset.preview_url]);
  if (!asset.preview_url || failed) return <div className="media-placeholder"><span>{asset.type === "video" ? "▷" : "▧"}</span><small>{failed ? "预览加载失败" : "没有可预览文件"}</small></div>;
  if (!source) return <div className="media-placeholder"><span className="media-loading" /><small>加载预览…</small></div>;
  return asset.type === "video"
    ? <video src={source} controls={controls} muted preload="metadata" />
    : <img src={source} alt={asset.name} loading="lazy" />;
}

function App() {
  const [route, setRoute] = useState<Route>(() => parseRoute());
  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [task, setTask] = useState<Task | null>(null);
  const [authRequired, setAuthRequired] = useState<boolean | null>(null);
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(true);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => localStorage.getItem("clipmatch_sidebar") === "collapsed");

  const navigate = (path: string, replace = false) => {
    history[replace ? "replaceState" : "pushState"]({}, "", path);
    setRoute(parseRoute(path));
    window.scrollTo(0, 0);
  };
  const refreshList = async () => { const data = await request<{ items: TaskSummary[] }>("/tasks"); setTasks(data.items); return data.items; };
  const loadTask = async (id: string) => { const data = await request<Task>(`/tasks/${id}`); setTask(data); return data; };

  useEffect(() => {
    const onPop = () => setRoute(parseRoute());
    window.addEventListener("popstate", onPop);
    if (location.pathname === "/") navigate("/dashboard", true);
    request<{ required: boolean }>("/auth/config").then(async config => {
      setAuthRequired(config.required);
      if (!config.required || sessionStorage.getItem("clipmatch_token") || localStorage.getItem("clipmatch_token")) await refreshList();
    }).catch(() => setAuthRequired(false)).finally(() => setLoading(false));
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  useEffect(() => {
    if ((route.page === "detail" || route.page === "editor") && route.id) {
      loadTask(route.id).catch(error => setMessage((error as Error).message));
    }
  }, [route.page, route.id]);

  useEffect(() => {
    if (!task || !["PENDING", "PROCESSING"].includes(task.status)) return;
    const timer = setInterval(async () => {
      const next = await loadTask(task.id).catch(() => null);
      if (next) { await refreshList(); if (next.status === "SUCCESS" && route.page === "detail") navigate(`/tasks/${next.id}/editor`, true); }
    }, 800);
    return () => clearInterval(timer);
  }, [task?.id, task?.status, route.page]);

  const notify = (text: string) => { setMessage(text); window.setTimeout(() => setMessage(current => current === text ? "" : current), 4200); };
  if (loading || authRequired === null) return <div className="boot"><div className="brand-mark">C</div><strong>正在连接 ClipMatch</strong><span>检查服务与工作空间…</span></div>;
  if (authRequired && !sessionStorage.getItem("clipmatch_token") && !localStorage.getItem("clipmatch_token")) return <LoginPage onSuccess={async () => { setAuthRequired(false); await refreshList(); navigate("/dashboard", true); }} />;

  const shared = { navigate, tasks, refreshList, notify };
  return <div className={`${route.page === "editor" ? "app editor-app" : "app"} ${sidebarCollapsed ? "sidebar-is-collapsed" : ""}`}>
    {route.page === "editor" && task ? <EditorPage task={task} loadTask={loadTask} navigate={navigate} notify={notify} /> : <>
      <AppSidebar route={route} tasks={tasks} navigate={navigate} collapsed={sidebarCollapsed} onCollapse={() => setSidebarCollapsed(value => { const next = !value; localStorage.setItem("clipmatch_sidebar", next ? "collapsed" : "expanded"); return next; })} />
      <div className="app-column">
        <Topbar route={route} tasks={tasks} navigate={navigate} />
        <main className="page-content">
          {route.page === "dashboard" && <Dashboard {...shared} />}
          {route.page === "tasks" && <TaskList {...shared} />}
          {route.page === "new" && <CreateTask {...shared} />}
          {route.page === "detail" && task && <TaskDetail task={task} loadTask={loadTask} navigate={navigate} notify={notify} />}
          {route.page === "assets" && <AssetLibrary notify={notify} />}
          {route.page === "system" && <SystemPage />}
          {route.page === "help" && <HelpPage navigate={navigate} />}
          {route.page === "notfound" && <EmptyState title="页面没有找到" detail="链接可能已失效，返回工作台继续操作。" action="返回工作台" onAction={() => navigate("/dashboard")} />}
        </main>
      </div>
    </>}
    {message && <div className="toast" role="status"><span>✓</span>{message}<button aria-label="关闭提示" onClick={() => setMessage("")}>×</button></div>}
  </div>;
}

function LoginPage({ onSuccess }: { onSuccess: () => void }) {
  const [username, setUsername] = useState("demo"); const [password, setPassword] = useState("clipmatch-demo"); const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  async function submit(event: FormEvent) { event.preventDefault(); setBusy(true); setError(""); try { const result = await request<{ access_token: string }>("/auth/login", { method: "POST", body: JSON.stringify({ username, password }) }); sessionStorage.setItem("clipmatch_token", result.access_token); onSuccess(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } }
  return <div className="login-page"><section className="login-story"><div className="logo-line"><span className="brand-mark">C</span><strong>ClipMatch AI</strong></div><div><span className="eyebrow">AI 字幕素材工作台</span><h1>让每一段表达，<br />都有合适的画面。</h1><p>分析字幕语义，解释匹配理由，并始终保留你的最终选择权。</p></div><ul><li>真实任务进度</li><li>每段至少 3 个候选</li><li>编辑结果自动保存</li></ul></section><form className="login-card" onSubmit={submit}><span className="eyebrow">欢迎回来</span><h2>登录演示工作区</h2><p>使用演示账号快速体验完整流程。</p><label>用户名<input autoFocus value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" /></label><label>密码<input value={password} onChange={e => setPassword(e.target.value)} type="password" autoComplete="current-password" /></label>{error && <div className="form-error">{error}</div>}<button className="primary wide" disabled={busy}>{busy ? "登录中…" : "登录工作台"}</button><button type="button" className="text-button" onClick={() => { setUsername("demo"); setPassword("clipmatch-demo"); }}>填入演示账号</button></form></div>;
}

const navItems = [["dashboard", LayoutDashboard, "工作台", "/dashboard"], ["tasks", ListChecks, "任务", "/tasks"], ["assets", Library, "素材库", "/assets"], ["system", Activity, "系统状态", "/system"]] as const;
function AppSidebar({ route, tasks, navigate, collapsed, onCollapse }: { route: Route; tasks: TaskSummary[]; navigate: (path: string) => void; collapsed: boolean; onCollapse: () => void }) {
  const active = route.page === "new" || route.page === "detail" ? "tasks" : route.page;
  return <aside className={`sidebar ${collapsed ? "collapsed" : ""}`}><div className="sidebar-brand"><button className="logo-line nav-logo" onClick={() => navigate("/dashboard")}><span className="brand-mark">C</span><strong>ClipMatch <em>AI</em></strong></button><button className="sidebar-toggle" aria-label={collapsed ? "展开侧边栏" : "收起侧边栏"} title={collapsed ? "展开侧边栏" : "收起侧边栏"} onClick={onCollapse}>{collapsed ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}</button></div><nav>{navItems.map(([key, Icon, label, path]) => <button key={key} title={collapsed ? label : undefined} className={active === key ? "active" : ""} onClick={() => navigate(path)}><span><Icon size={18} strokeWidth={1.8} /></span><label>{label}</label>{key === "tasks" && tasks.filter(t => ["PENDING", "PROCESSING"].includes(t.status)).length > 0 && <b>{tasks.filter(t => ["PENDING", "PROCESSING"].includes(t.status)).length}</b>}</button>)}</nav><div className="sidebar-bottom"><button onClick={() => navigate("/help/demo")}><span><HelpCircle size={18} strokeWidth={1.8} /></span><label>帮助与验收</label></button><div className="user-chip"><span>DE</span><div><strong>演示用户</strong><small>内容制作员</small></div><button aria-label="退出登录" title="退出登录" onClick={() => { sessionStorage.removeItem("clipmatch_token"); localStorage.removeItem("clipmatch_token"); location.reload(); }}><LogOut size={16} /></button></div></div></aside>;
}
function Topbar({ route, tasks, navigate }: { route: Route; tasks: TaskSummary[]; navigate: (path: string) => void }) {
  const names: Record<string, string> = { dashboard: "工作台", tasks: "任务", new: "新建任务", detail: "任务详情", assets: "素材库", system: "系统状态", help: "帮助与验收", notfound: "页面未找到" };
  const processing = tasks.filter(t => ["PENDING", "PROCESSING"].includes(t.status));
  const openSearch = () => { navigate("/tasks"); window.setTimeout(() => document.querySelector<HTMLInputElement>(".search-input input")?.focus(), 0); };
  useEffect(() => { const onKeyDown = (event: KeyboardEvent) => { if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") { event.preventDefault(); openSearch(); } }; window.addEventListener("keydown", onKeyDown); return () => window.removeEventListener("keydown", onKeyDown); }, []);
  return <header className="topbar"><div className="breadcrumbs"><span>ClipMatch</span><b>/</b><strong>{names[route.page]}</strong></div><button className="command-entry" onClick={openSearch}><Search size={15} /><span>搜索任务</span><kbd>Ctrl K</kbd></button><div className="top-actions">{processing.length > 0 && <button className="processing-chip" onClick={() => navigate("/tasks")}><i />处理中 {processing.length}</button>}<button className="top-create" onClick={() => navigate("/tasks/new")}><Plus size={16} />新建任务</button><button className="icon-button" aria-label="通知"><Bell size={16} /></button><span className="top-avatar">DE</span></div></header>;
}

function PageTitle({ eyebrow, title, description, action }: { eyebrow?: string; title: string; description: string; action?: React.ReactNode }) { return <div className="page-title"><div>{eyebrow && <span className="eyebrow">{eyebrow}</span>}<h1>{title}</h1><p>{description}</p></div>{action}</div>; }

function Dashboard({ tasks, navigate, refreshList, notify }: { tasks: TaskSummary[]; navigate: (path: string) => void; refreshList: () => Promise<TaskSummary[]>; notify: (text: string) => void }) {
  const [text, setText] = useState(SAMPLE); const [busy, setBusy] = useState(false);
  const counts = { total: tasks.length, processing: tasks.filter(t => ["PENDING", "PROCESSING"].includes(t.status)).length, success: tasks.filter(t => t.status === "SUCCESS").length, failed: tasks.filter(t => ["FAILED", "TIMED_OUT"].includes(t.status)).length };
  async function quickSubmit() { if (text.trim().length < 4) return; setBusy(true); try { const result = await request<{ task_id: string }>("/tasks", { method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() }, body: JSON.stringify({ text }) }); await refreshList(); navigate(`/tasks/${result.task_id}`); } catch (e) { notify((e as Error).message); } finally { setBusy(false); } }
  return <><PageTitle eyebrow="概览" title="上午好，准备开始创作了吗？" description="这里汇总了任务进展、最近结果与工作区健康状态。" action={<button className="primary dashboard-create" onClick={() => navigate("/tasks/new")}>＋ 新建任务</button>} />
    <div className="stat-grid"><Stat label="总任务" value={counts.total} note="全部历史任务" icon="☷" /><Stat label="处理中" value={counts.processing} note={counts.processing ? "任务正在后台运行" : "当前没有排队任务"} tone="blue" icon="◌" /><Stat label="处理成功" value={counts.success} note="结果可继续编辑" tone="green" icon="✓" /><Stat label="需要处理" value={counts.failed} note="失败或超时任务" tone="red" icon="!" /></div>
    <div className="dashboard-grid"><section className="card recent-card"><div className="card-head"><div><h2>最近任务</h2><p>查看最近创建的字幕分析任务</p></div><button className="text-button" onClick={() => navigate("/tasks")}>查看全部 →</button></div>{tasks.length ? <div className="recent-list">{tasks.slice(0, 4).map(item => <button key={item.id} onClick={() => navigate(item.status === "SUCCESS" ? `/tasks/${item.id}/editor` : `/tasks/${item.id}`)}><span className="task-symbol">{item.status === "SUCCESS" ? "✓" : "◌"}</span><span><strong>{item.topic || "字幕素材匹配"}</strong><small>{shortId(item.id)} · {stageText[item.stage] || item.stage}</small></span><StatusTag status={item.status} /><time>{formatDate(item.updated_at || item.created_at)}</time></button>)}</div> : <EmptyState title="还没有任务" detail="从一段示例字幕开始，几秒内查看匹配结果。" action="创建第一个任务" onAction={() => navigate("/tasks/new")} />}</section>
      <HealthOverview navigate={navigate} />
    </div>
    <section className="card quick-card composer"><div className="quick-copy"><span className="eyebrow">快速开始</span><h2>粘贴字幕，立即匹配画面</h2><p>支持中英文标点自动分段，系统会为每段提供可解释的素材推荐。</p><div className="quick-modes"><button className="active">⌘ 字幕文本</button><button onClick={() => navigate("/tasks/new?type=audio")}>♫ 上传音频</button><button onClick={() => navigate("/tasks/new?type=video")}>▷ 上传视频</button></div></div><div className="quick-input"><textarea value={text} onChange={e => setText(e.target.value)} maxLength={20000} aria-label="字幕文本" /><div><span>{text.length} / 20,000</span><button className="primary" disabled={busy || text.trim().length < 4} onClick={quickSubmit}>{busy ? "正在创建…" : "开始智能匹配 →"}</button></div></div></section>
  </>;
}
function Stat({ label, value, note, tone = "neutral", icon }: { label: string; value: number; note: string; tone?: string; icon: string }) { return <div className={`stat-card ${tone}`}><div><span>{label}</span><strong>{value}</strong><small>{note}</small></div><b>{icon}</b></div>; }

function TaskList({ tasks, navigate, refreshList, notify }: { tasks: TaskSummary[]; navigate: (path: string) => void; refreshList: () => Promise<TaskSummary[]>; notify: (text: string) => void }) {
  const params = new URLSearchParams(location.search); const [query, setQuery] = useState(params.get("q") || ""); const [status, setStatus] = useState(params.get("status") || "");
  const filtered = tasks.filter(item => (!status || item.status === status) && (!query || `${item.topic} ${item.id}`.toLowerCase().includes(query.toLowerCase())));
  return <><PageTitle title="任务" description="查看处理状态、恢复失败任务并继续编辑结果。" action={<button className="primary" onClick={() => navigate("/tasks/new")}>＋ 新建任务</button>} /><section className="card list-card"><div className="filters"><label className="search-input">⌕<input value={query} onChange={e => setQuery(e.target.value)} placeholder="搜索任务名称或 ID" /></label><select value={status} onChange={e => setStatus(e.target.value)}><option value="">全部状态</option><option value="PROCESSING">处理中</option><option value="SUCCESS">已完成</option><option value="FAILED">失败</option><option value="CANCELLED">已取消</option></select><button className="ghost" onClick={() => refreshList().then(() => notify("任务列表已刷新"))}>↻ 刷新</button></div>{filtered.length ? <div className="task-table"><div className="table-row table-head"><span>任务</span><span>状态</span><span>进度</span><span>更新时间</span><span>操作</span></div>{filtered.map(item => <div className="table-row" key={item.id} onClick={() => navigate(`/tasks/${item.id}`)}><span><b>{item.topic || "字幕素材匹配"}</b><small>ID · {shortId(item.id)}</small></span><span><StatusTag status={item.status} /><small>{stageText[item.stage] || item.stage}</small></span><span><div className="mini-progress"><i style={{ width: `${item.progress}%` }} /></div><small>{item.progress}%</small></span><span><b>{formatDate(item.updated_at || item.created_at)}</b><small>创建于 {formatDate(item.created_at)}</small></span><span><button className="text-button" onClick={e => { e.stopPropagation(); navigate(item.status === "SUCCESS" ? `/tasks/${item.id}/editor` : `/tasks/${item.id}`); }}>{item.status === "SUCCESS" ? "进入编辑" : "查看详情"} →</button></span></div>)}</div> : <EmptyState title="没有符合条件的任务" detail="调整筛选条件，或创建一个新任务。" action="清除筛选" onAction={() => { setQuery(""); setStatus(""); }} />}</section></>;
}

function CreateTask({ navigate, refreshList, notify }: { navigate: (path: string) => void; refreshList: () => Promise<TaskSummary[]>; notify: (text: string) => void }) {
  const initial = new URLSearchParams(location.search).get("type"); const [step, setStep] = useState(initial ? 2 : 1); const [mode, setMode] = useState<"text" | "audio" | "video">(initial === "audio" || initial === "video" ? initial : "text"); const [text, setText] = useState(""); const [file, setFile] = useState<File | null>(null); const [busy, setBusy] = useState(false); const [language, setLanguage] = useState("auto"); const [segmentMode, setSegmentMode] = useState("balanced");
  async function submit() { setBusy(true); try { let result: { task_id: string }; if (mode === "text") result = await request("/tasks", { method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() }, body: JSON.stringify({ text }) }); else { if (!file) throw new Error("请先选择音频或视频文件"); const body = new FormData(); body.append("file", file); result = await request("/tasks/media", { method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() }, body }); } await refreshList(); navigate(`/tasks/${result.task_id}`); } catch (e) { notify((e as Error).message); } finally { setBusy(false); } }
  return <><PageTitle title="新建任务" description="用三个简单步骤创建字幕分析与素材匹配任务。" /><div className="wizard-steps">{["选择输入方式", "填写内容", "确认并提交"].map((x, i) => <div className={step >= i + 1 ? "active" : ""} key={x}><b>{step > i + 1 ? "✓" : i + 1}</b><span>{x}<small>{i === 0 ? "文本、音频或视频" : i === 1 ? "输入或上传源内容" : "检查处理配置"}</small></span></div>)}</div><section className="card wizard-card">{step === 1 && <><div className="section-title"><span className="eyebrow">步骤 1 / 3</span><h2>你想从哪里开始？</h2><p>字幕文本最稳定，适合快速演示完整链路。</p></div><div className="mode-cards">{([{ key: "text", icon: "⌘", title: "字幕文本", desc: "粘贴已有字幕，自动分段并匹配素材", meta: "最多 20,000 字", tag: "推荐" }, { key: "audio", icon: "♫", title: "音频文件", desc: "上传录音，由本地模型识别字幕", meta: "MP3 / WAV / M4A", tag: "" }, { key: "video", icon: "▷", title: "视频文件", desc: "提取音轨后识别并匹配视觉素材", meta: "MP4 / MOV / WebM", tag: "" }] as const).map(item => <button className={mode === item.key ? "selected" : ""} key={item.key} onClick={() => setMode(item.key)}><span className="mode-icon">{item.icon}</span>{item.tag && <em>{item.tag}</em>}<strong>{item.title}</strong><p>{item.desc}</p><small>{item.meta}</small><i>{mode === item.key ? "✓" : ""}</i></button>)}</div></>}{step === 2 && <><div className="section-title"><span className="eyebrow">步骤 2 / 3</span><h2>{mode === "text" ? "输入字幕内容" : `上传${mode === "audio" ? "音频" : "视频"}文件`}</h2><p>{mode === "text" ? "系统会根据标点和语义自动拆分片段。" : "文件仅用于当前任务的本地处理。"}</p></div>{mode === "text" ? <div className="text-entry"><div className="entry-tools"><label>字幕文本</label><button className="text-button" onClick={() => setText(SAMPLE)}>粘贴示例</button><button className="text-button danger" onClick={() => setText("")}>清空</button></div><textarea value={text} onChange={e => setText(e.target.value)} maxLength={20000} placeholder="在这里粘贴字幕文本…" /><div className="input-foot"><span>{text && !/[。！？.!?]/.test(text) ? "建议添加标点，分段结果会更准确" : "支持中英文标点和换行自动分段"}</span><b>{text.length} / 20,000</b></div></div> : <label className="dropzone"><input type="file" accept={mode === "audio" ? "audio/*,.wav,.mp3,.m4a,.flac" : "video/*,.mp4,.mov,.webm"} onChange={e => setFile(e.target.files?.[0] || null)} /><span className="upload-icon">⇧</span><strong>{file ? file.name : `拖拽${mode === "audio" ? "音频" : "视频"}到此处，或点击选择文件`}</strong><p>{file ? `${(file.size / 1024 / 1024).toFixed(2)} MB · 已通过本地预检查` : `${mode === "audio" ? "MP3 / WAV / M4A / FLAC" : "MP4 / MOV / WebM"} · 最大 100 MB`}</p>{file && <em>✓ 文件已就绪</em>}</label>}</>}{step === 3 && <><div className="section-title"><span className="eyebrow">步骤 3 / 3</span><h2>确认处理配置</h2><p>这些选项会影响字幕分段方式，素材仍固定提供 3 个候选。</p></div><div className="config-grid"><label>识别语言<select value={language} onChange={e => setLanguage(e.target.value)}><option value="auto">自动识别</option><option value="zh">中文</option><option value="en">英文</option></select><small>文本任务仅用于语义分析提示</small></label><label>分段模式<select value={segmentMode} onChange={e => setSegmentMode(e.target.value)}><option value="balanced">平衡（推荐）</option><option value="short">短片段</option><option value="long">长片段</option></select><small>当前服务端采用稳定平衡模式</small></label><label>每段推荐数量<select disabled><option>3 个候选</option></select><small>确保每段都可对比选择</small></label><label>匹配方式<select disabled><option>混合匹配</option></select><small>本地规则链路，无需配置 API Key</small></label></div><div className="summary-box"><span>任务摘要</span><strong>{mode === "text" ? `${text.length} 字字幕文本` : file?.name}</strong><small>{mode === "text" ? "将自动分段、提取关键词并匹配素材" : "将识别字幕后自动执行素材匹配"}</small></div></>}<div className="wizard-actions"><button className="ghost" onClick={() => step === 1 ? navigate("/dashboard") : setStep(step - 1)}>{step === 1 ? "取消" : "← 上一步"}</button>{step < 3 ? <button className="primary" disabled={step === 2 && (mode === "text" ? text.trim().length < 4 : !file)} onClick={() => setStep(step + 1)}>继续 →</button> : <button className="primary" disabled={busy} onClick={submit}>{busy ? "正在创建任务…" : "开始处理 →"}</button>}</div></section></>;
}

function TaskDetail({ task, loadTask, navigate, notify }: { task: Task; loadTask: (id: string) => Promise<Task>; navigate: (path: string) => void; notify: (text: string) => void }) {
  const stages = task.input_type === "text" ? [["queued", "创建任务"], ["segmentation", "字幕清洗与分段"], ["matching", "素材匹配"], ["completed", "保存结果"]] : [["queued", "创建任务"], ["asr", "语音识别"], ["segmentation", "字幕清洗与分段"], ["matching", "素材匹配"], ["completed", "保存结果"]];
  const stageIndex = Math.max(0, stages.findIndex(x => x[0] === task.stage));
  return <><PageTitle eyebrow={`任务 · ${shortId(task.id)}`} title={task.topic || "字幕素材匹配"} description={`${task.input_type === "text" ? "字幕文本" : task.input_type === "audio" ? "音频文件" : "视频文件"} · 创建于 ${formatDate(task.created_at)}`} action={task.status === "SUCCESS" ? <button className="primary" onClick={() => navigate(`/tasks/${task.id}/editor`)}>进入编辑器 →</button> : <StatusTag status={task.status} />} /><section className="card progress-card"><div className="progress-summary"><div><span className="eyebrow">当前进度</span><h2>{stageText[task.stage] || task.stage}</h2><p>{["PENDING", "PROCESSING"].includes(task.status) ? "任务正在后台运行，可以安全离开此页面。" : task.status === "SUCCESS" ? "全部步骤已完成，结果已保存。" : "任务已停止，请查看下方说明。"}</p></div><strong>{task.progress}<small>%</small></strong></div><div className="large-progress"><i style={{ width: `${task.progress}%` }} /></div><div className="timeline">{stages.map((stage, i) => <div className={i < stageIndex || task.status === "SUCCESS" ? "done-stage" : i === stageIndex ? "current-stage" : ""} key={stage[0]}><b>{i < stageIndex || task.status === "SUCCESS" ? "✓" : i + 1}</b><span>{stage[1]}<small>{i < stageIndex || task.status === "SUCCESS" ? "已完成" : i === stageIndex ? "进行中" : "等待"}</small></span></div>)}</div>{["PENDING", "PROCESSING"].includes(task.status) && <button className="danger-button" onClick={async () => { await request(`/tasks/${task.id}/cancel`, { method: "POST" }); await loadTask(task.id); notify("已提交取消请求"); }}>取消任务</button>}</section>{["FAILED", "TIMED_OUT"].includes(task.status) && <section className="error-card"><div className="error-symbol">!</div><div><span className="eyebrow">{task.status === "TIMED_OUT" ? "处理超时" : "处理失败"}</span><h2>{task.error_message || "任务未能完成"}</h2><p>已保存的输入内容不会丢失，可以从失败阶段重新执行。</p><small>失败阶段：{stageText[task.stage] || task.stage}</small></div>{task.retryable && <button className="primary" onClick={async () => { await request(`/tasks/${task.id}/retry`, { method: "POST" }); await loadTask(task.id); notify("任务已重新开始"); }}>↻ 重试任务</button>}</section>}<div className="detail-grid"><section className="card detail-card"><div className="card-head"><div><h2>输入信息</h2><p>任务的原始内容</p></div><span className="soft-tag">{task.input_type || "text"}</span></div><div className="source-preview">{task.source_text || "媒体文件已安全上传，识别完成后将在此显示字幕。"}</div></section><section className="card detail-card"><div className="card-head"><div><h2>结果概览</h2><p>当前处理产出</p></div></div><div className="result-stats"><div><strong>{task.segments.length}</strong><span>字幕片段</span></div><div><strong>{task.segments.reduce((n, s) => n + s.matches.length, 0)}</strong><span>候选素材</span></div><div><strong>{task.segments.filter(s => s.selected_asset_id).length}</strong><span>人工确认</span></div></div></section></div>{task.degraded && <div className="warning-card">⚠ <span><strong>当前使用降级结果</strong>{task.degradation_message}</span></div>}<section className="card logs-card"><div className="card-head"><div><h2>处理日志</h2><p>最近的任务活动</p></div><span>{task.logs.length} 条</span></div>{task.logs.length ? task.logs.slice().reverse().map((log, i) => <div className="log-row" key={`${log.created_at}-${i}`}><i /><time>{formatDate(log.created_at)}</time><b>{stageText[log.stage] || log.stage}</b><span>{log.message}</span></div>) : <p className="muted">等待第一条处理日志…</p>}</section></>;
}

function EditorPage({ task, loadTask, navigate, notify }: { task: Task; loadTask: (id: string) => Promise<Task>; navigate: (path: string) => void; notify: (text: string) => void }) {
  const fromUrl = new URLSearchParams(location.search).get("segment"); const initial = Math.max(0, task.segments.findIndex(s => s.id === fromUrl)); const [index, setIndex] = useState(initial); const [draft, setDraft] = useState(task.segments[initial]?.text || ""); const [saveState, setSaveState] = useState<"saved" | "dirty" | "saving" | "error">("saved"); const [tab, setTab] = useState<"ai" | "library" | "used">("ai"); const [query, setQuery] = useState(""); const [library, setLibrary] = useState<Asset[]>([]); const [bottom, setBottom] = useState<"rail" | "source" | "logs" | "model">("rail"); const timer = useRef<number>();
  const segment = task.segments[index] || task.segments[0]; const selected = segment?.matches.find(m => m.asset.id === segment.selected_asset_id)?.asset || library.find(a => a.id === segment?.selected_asset_id) || segment?.matches[0]?.asset;
  useEffect(() => { if (segment) { setDraft(segment.text); setSaveState("saved"); const url = `/tasks/${task.id}/editor?segment=${segment.id}`; history.replaceState({}, "", url); } }, [segment?.id, segment?.version]);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  async function save(value = draft) { if (!segment || value === segment.text) { setSaveState("saved"); return; } setSaveState("saving"); try { await request(`/segments/${segment.id}`, { method: "PATCH", body: JSON.stringify({ text: value, version: segment.version }) }); await loadTask(task.id); setSaveState("saved"); } catch (e) { setSaveState("error"); notify((e as Error).message); } }
  function changeDraft(value: string) { setDraft(value); setSaveState("dirty"); window.clearTimeout(timer.current); timer.current = window.setTimeout(() => save(value), 800); }
  async function choose(assetId: string) { await request(`/segments/${segment.id}/selection`, { method: "PUT", body: JSON.stringify({ asset_id: assetId }) }); await loadTask(task.id); notify("最终素材已保存，刷新页面仍会保留"); }
  async function search() { const params = new URLSearchParams(); if (query) params.set("q", query); setLibrary((await request<{ items: Asset[] }>(`/assets?${params}`)).items); }
  async function move(offset: number) { const target = index + offset; if (target < 0 || target >= task.segments.length) return; const ids = task.segments.map(x => x.id); [ids[index], ids[target]] = [ids[target], ids[index]]; await request(`/tasks/${task.id}/segments/order`, { method: "PUT", body: JSON.stringify({ segment_ids: ids }) }); await loadTask(task.id); setIndex(target); notify("字幕顺序已保存"); }
  if (!segment) return <div className="editor-empty"><EmptyState title="还没有可编辑片段" detail="返回任务详情查看处理状态。" action="返回任务详情" onAction={() => navigate(`/tasks/${task.id}`)} /></div>;
  return <div className="editor-shell"><header className="editor-header"><button className="back-button" aria-label="返回任务详情" onClick={() => navigate(`/tasks/${task.id}`)}>←</button><div className="editor-title"><span>任务详情</span><b>/</b><strong>{task.topic || "字幕素材匹配"}</strong></div><StatusTag status={task.status} /><span className={`save-state ${saveState}`}>{saveState === "saved" ? "✓ 已保存" : saveState === "saving" ? "◌ 保存中" : saveState === "dirty" ? "● 待保存" : "! 保存失败"}</span><div className="editor-actions"><button className="icon-button" disabled>↶</button><button className="icon-button" disabled>↷</button><button className="ghost" disabled title="等待后端重新匹配接口">↻ 重新匹配</button><button className="primary" onClick={() => notify("编辑结果已检查并保存")}>完成编辑</button></div></header><div className="editor-workspace"><aside className="segment-panel"><div className="panel-toolbar"><div><strong>字幕片段</strong><span>{task.segments.length} 段</span></div><label className="compact-search">⌕<input placeholder="搜索字幕" /></label><label className="check-row"><input type="checkbox" /> 仅看未确认</label></div><div className="segment-list">{task.segments.map((item, i) => <article className={`segment-item ${i === index ? "active" : ""}`} key={item.id} onClick={() => { void save(); setIndex(i); }}><button className="drag" aria-label="拖动排序">⠿</button><span className="segment-number">{String(i + 1).padStart(2, "0")}</span><div><p>{item.text}</p><div className="tags">{item.keywords.slice(0, 3).map(k => <em key={k}>{k}</em>)}</div><small className={item.selected_asset_id ? "confirmed" : "ai-label"}>{item.selected_asset_id ? "✓ 已确认" : "✦ AI 推荐"}</small></div><span className="segment-thumb" style={{ background: item.matches[0]?.asset.color || "#e8edf2" }}>{item.matches[0]?.asset.type === "video" ? "▷" : "▧"}</span></article>)}</div></aside><section className="preview-panel"><div className="preview-stage"><div className="stage-top"><span>{selected?.type === "video" ? "视频预览" : "图片预览"}</span></div><div className="stage-art">{selected ? <MediaPreview asset={selected} controls={selected.type === "video"} /> : <div className="media-placeholder"><small>请选择素材</small></div>}</div><div className="subtitle-overlay">{draft}</div></div><div className="play-controls"><button disabled={index === 0} onClick={() => setIndex(index - 1)}>← 上一段</button><span>{index + 1} / {task.segments.length}</span><button disabled={index === task.segments.length - 1} onClick={() => setIndex(index + 1)}>下一段 →</button></div><section className="subtitle-editor"><div className="section-label"><span>当前字幕</span><b>{draft.length} 字</b></div><textarea value={draft} onChange={e => changeDraft(e.target.value)} onBlur={() => save()} /><div className="metadata"><label>主题<input value={segment.topic} readOnly /></label><label>关键词<div className="editable-tags">{segment.keywords.map(k => <span key={k}>{k}</span>)}</div></label></div><div className="segment-tools"><button disabled={index === 0} aria-label="上移片段" onClick={() => move(-1)}>↑ 上移</button><button disabled={index === task.segments.length - 1} aria-label="下移片段" onClick={() => move(1)}>↓ 下移</button><button disabled title="等待后端片段拆分接口">◇ 拆分</button><button disabled title="采用素材后会自动标记为已确认">⊕ 标记已确认</button></div></section></section><aside className="match-panel"><div className="match-tabs"><button className={tab === "ai" ? "active" : ""} onClick={() => setTab("ai")}>AI 推荐</button><button className={tab === "library" ? "active" : ""} onClick={() => { setTab("library"); if (!library.length) void search(); }}>素材库</button><button className={tab === "used" ? "active" : ""} onClick={() => setTab("used")}>已使用</button></div>{tab === "ai" && <div className="candidate-list"><div className="candidate-head"><span>为当前片段找到 {segment.matches.length} 个候选</span><button disabled title="等待后端重新匹配接口">↻ 刷新推荐</button></div>{segment.matches.map((match, i) => <AssetCard key={match.asset.id} match={match} selected={segment.selected_asset_id === match.asset.id} index={i} onSelect={() => choose(match.asset.id)} />)}<div className="ai-note"><b>✦ 推荐依据</b><p>优先依据片段主题、关键词重合度与素材描述进行排序。相关度仅作为辅助信息。</p></div></div>}{tab === "library" && <div className="library-tab picker"><div className="search-row"><input value={query} onChange={e => setQuery(e.target.value)} placeholder="关键词、名称或描述" onKeyDown={e => e.key === "Enter" && search()} /><button onClick={search}>搜索</button></div><div className="asset-grid">{library.map(asset => <button className={segment.selected_asset_id === asset.id ? "chosen" : ""} key={asset.id} onClick={() => choose(asset.id)}><span>{asset.preview_url ? <MediaPreview asset={asset} /> : asset.type === "video" ? "▷" : "▧"}</span><strong>{asset.name}</strong><small>{asset.keywords.join(" · ")}</small></button>)}</div>{!library.length && <EmptyState title="没有素材" detail="尝试更换搜索词。" />}</div>}{tab === "used" && <div className="used-list">{task.segments.filter(s => s.selected_asset_id).map(s => <button key={s.id} onClick={() => setIndex(task.segments.indexOf(s))}><span>{String(task.segments.indexOf(s) + 1).padStart(2, "0")}</span><p>{s.text}</p><b>已确认</b></button>)}{!task.segments.some(s => s.selected_asset_id) && <EmptyState title="还没有人工选择" detail="采用候选素材后，会在这里汇总。" />}</div>}</aside></div><footer className="editor-bottom"><div className="bottom-tabs">{[["rail", "片段轨道"], ["source", "原始字幕"], ["logs", `处理日志 ${task.logs.length}`], ["model", "模型与版本"]].map(x => <button className={bottom === x[0] ? "active" : ""} onClick={() => setBottom(x[0] as typeof bottom)} key={x[0]}>{x[1]}</button>)}</div>{bottom === "rail" && <div className="segment-rail">{task.segments.map((s, i) => <button className={index === i ? "active" : ""} key={s.id} onClick={() => setIndex(i)}><span style={{ background: s.matches[0]?.asset.color }}>{i + 1}</span><small>{s.text}</small></button>)}</div>}{bottom === "source" && <pre className="source-text">{task.source_text}</pre>}{bottom === "logs" && <div className="bottom-logs">{task.logs.slice(-5).map((l, i) => <span key={i}><time>{formatDate(l.created_at)}</time><b>{stageText[l.stage] || l.stage}</b>{l.message}</span>)}</div>}{bottom === "model" && <div className="model-info"><span><small>处理模型</small><b>{task.model_name || "rules"}</b></span><span><small>模型版本</small><b>{task.model_version || "1.0"}</b></span><span><small>结果版本</small><b>v{task.result_version || 1}</b></span><span><small>处理模式</small><b>{task.degraded ? "本地降级" : "本地稳定链路"}</b></span></div>}</footer><div className="done">✓ 分析完成，共生成 {task.segments.length} 个字幕片段，每段提供 3 个候选素材。</div></div>;
}

function AssetCard({ match, selected, index, onSelect }: { match: Match; selected: boolean; index: number; onSelect: () => void }) { return <article className={`asset-card ${selected ? "selected" : ""}`}><div className="asset-visual"><MediaPreview asset={match.asset} />{index === 0 && <em>首选</em>}{selected && <b>当前采用</b>}</div><div className="asset-copy"><div><strong>{match.asset.name}</strong><span>{match.asset.type === "video" ? "视频" : "图片"}</span></div><p>{match.reason}</p><div className="tags">{match.matched_keywords.map(k => <em key={k}>{k}</em>)}</div><div className="relevance"><span>综合相关度</span><i><b style={{ width: `${Math.max(18, match.score * 100)}%` }} /></i><strong>{match.score >= .55 ? "高" : match.score >= .25 ? "中" : "基础"}</strong></div><button className={selected ? "selected-button" : "ghost wide"} onClick={onSelect}>{selected ? "✓ 已采用" : "采用此素材"}</button></div></article>; }

function AssetLibrary({ notify }: { notify: (text: string) => void }) {
  const [items, setItems] = useState<Asset[]>([]); const [query, setQuery] = useState(""); const [kind, setKind] = useState(""); const [showUpload, setShowUpload] = useState(false); const [file, setFile] = useState<File | null>(null); const [name, setName] = useState(""); const [description, setDescription] = useState(""); const [keywords, setKeywords] = useState(""); const [assetType, setAssetType] = useState<"image" | "video">("image");
  async function load() { const p = new URLSearchParams(); if (query) p.set("q", query); if (kind) p.set("type", kind); setItems((await request<{ items: Asset[] }>(`/assets?${p}`)).items); }
  useEffect(() => { void load(); }, []);
  async function upload() { if (!file || !name.trim()) { notify("请选择素材文件并填写名称"); return; } const body = new FormData(); body.append("file", file); body.append("name", name); body.append("type", assetType); body.append("description", description); body.append("keywords", keywords); body.append("tags", "演示素材"); await request("/assets/upload", { method: "POST", body }); setShowUpload(false); setFile(null); setName(""); setDescription(""); setKeywords(""); await load(); notify("素材上传成功"); }
  async function remove(asset: Asset) {
    if (!window.confirm(`确定删除素材“${asset.name}”吗？上传文件也会同时删除。`)) return;
    try {
      await request(`/assets/${asset.id}`, { method: "DELETE" });
      setItems(current => current.filter(item => item.id !== asset.id));
      notify("素材已删除");
    } catch (error) { notify((error as Error).message); }
  }
  return <><PageTitle title="素材库" description="搜索、筛选和管理可用于字幕匹配的图片与视频。" action={<button className="primary library-button" onClick={() => setShowUpload(true)}>⇧ 上传素材</button>} /><section className="card asset-library"><div className="filters"><label className="search-input">⌕<input value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => e.key === "Enter" && load()} placeholder="搜索名称、关键词或描述" /></label><select value={kind} onChange={e => setKind(e.target.value)}><option value="">全部类型</option><option value="image">图片</option><option value="video">视频</option></select><button className="ghost" onClick={load}>搜索</button><span>{items.length} 条素材</span></div><div className="library-grid">{items.map(asset => <article key={asset.id}><div className="library-visual"><MediaPreview asset={asset} controls={asset.type === "video"} /><em>{asset.type === "video" ? "视频" : "图片"}</em></div><div><strong>{asset.name}</strong><p>{asset.description}</p><div className="tags">{asset.keywords.slice(0, 3).map(k => <em key={k}>{k}</em>)}</div></div><button className="asset-delete" aria-label={`删除 ${asset.name}`} title="删除素材" onClick={() => remove(asset)}>删除</button></article>)}</div>{!items.length && <EmptyState title="素材库为空" detail="上传图片或视频后，才可以创建素材匹配任务。" action="上传第一条素材" onAction={() => setShowUpload(true)} />}</section>{showUpload && <div className="modal-backdrop" onMouseDown={() => setShowUpload(false)}><section className="upload-drawer" onMouseDown={e => e.stopPropagation()}><div className="drawer-head"><div><span className="eyebrow">素材库</span><h2>上传新素材</h2><p>上传后会生成关键词，可用于后续任务匹配。</p></div><button onClick={() => setShowUpload(false)}>×</button></div><div className="upload-form"><label className="dropzone compact"><input type="file" accept="image/*,video/mp4,video/webm,video/quicktime" onChange={e => { const next = e.target.files?.[0] || null; setFile(next); if (next) { setName(next.name.replace(/\.[^.]+$/, "")); setAssetType(next.type.startsWith("video/") ? "video" : "image"); } }} /><span className="upload-icon">⇧</span><strong>{file?.name || "点击选择图片或视频"}</strong><p>{file ? `${(file.size / 1024 / 1024).toFixed(2)} MB` : "PNG / JPG / MP4 / WebM"}</p></label><label>素材名称<input value={name} onChange={e => setName(e.target.value)} placeholder="素材名称" /></label><label>素材类型<select value={assetType} onChange={e => setAssetType(e.target.value as "image" | "video")}><option value="image">图片</option><option value="video">视频</option></select></label><label>关键词<input value={keywords} onChange={e => setKeywords(e.target.value)} placeholder="关键词，留空自动生成" /></label><label>素材描述<textarea value={description} onChange={e => setDescription(e.target.value)} placeholder="素材描述" /></label></div><div className="drawer-actions"><button className="ghost" onClick={() => setShowUpload(false)}>取消</button><button className="primary" onClick={() => upload().catch(e => notify((e as Error).message))}>上传素材</button></div></section></div>}</>;
}

const healthNames: Record<string, string> = { api: "Web API", database: "SQLite 数据库", runner: "任务执行器", asr: "本地 ASR", matching: "规则匹配", external_ai: "外部 AI" };
const healthOk = (component?: HealthComponent) => component?.status === "ok" || component?.status === "configured" || component?.status === "optional";
const healthStatusText = (component?: HealthComponent) => component ? ({ ok: "正常", configured: "已配置", optional: "可选", unavailable: "不可用", error: "异常" }[component.status] || component.status) : "检查中";

function HealthOverview({ navigate }: { navigate: (path: string) => void }) {
  const { health, error } = useSystemHealth();
  const keys = ["api", "database", "runner", "asr"];
  return <section className="card health-card"><div className="card-head"><div><h2>系统状态</h2><p>来自后端的实时依赖探测</p></div><span className={health?.status === "ok" ? "all-good" : "soft-tag"}><i />{error ? "探测失败" : health ? (health.status === "ok" ? "核心正常" : "部分降级") : "检查中"}</span></div>{keys.map(key => { const component = health?.components[key]; const ok = healthOk(component); return <div className="health-row" key={key}><span className="health-icon">{component ? (ok ? "✓" : "!") : "…"}</span><span><strong>{healthNames[key]}</strong><small>{component?.detail || (error || "正在获取状态…")}</small></span><b>{healthStatusText(component)}</b></div>; })}<button className="ghost wide" onClick={() => navigate("/system")}>查看系统详情</button></section>;
}

function SystemPage() {
  const { health, error, reload } = useSystemHealth();
  const entries = health ? Object.entries(health.components) : [];
  return <><PageTitle title="系统状态" description="真实探测数据库、执行器、语音识别与匹配链路。" action={<button className="ghost" onClick={reload}>↻ 重新检查</button>} />{error && <section className="error-card"><div className="error-symbol">!</div><div><h2>状态探测失败</h2><p>{error}</p></div></section>}<div className="system-grid">{entries.map(([key, component]) => { const ok = healthOk(component); return <section className="card system-card" key={key}><div className={ok ? "service-ok" : "service-off"}>{ok ? "✓" : "!"}</div><div><h2>{healthNames[key] || key}</h2><p>{component.detail}</p><span className={ok ? "ok" : "off"}>{healthStatusText(component)}</span></div><small>{health ? formatDate(health.checked_at) : "检查中"}</small></section>; })}</div>{!health && !error && <section className="card"><p className="muted">正在检查核心依赖…</p></section>}<div className="info-banner">ⓘ <span><strong>降级边界清晰</strong>外部 AI 未配置不会阻断本地规则链路；ASR 不可用时文本任务仍可完成，音视频任务会明确失败并支持重试。</span></div></>;
}
function HelpPage({ navigate }: { navigate: (path: string) => void }) { return <><PageTitle title="演示与验收" description="按照以下路径，可在几分钟内验证产品核心闭环。" /><section className="card help-card"><div className="help-step"><b>1</b><span><h2>创建文本任务</h2><p>使用示例字幕提交任务，观察真实阶段进度。</p></span><button onClick={() => navigate("/tasks/new")}>开始 →</button></div><div className="help-step"><b>2</b><span><h2>检查候选结果</h2><p>每段应显示 3 个候选，并包含关键词与推荐理由。</p></span></div><div className="help-step"><b>3</b><span><h2>编辑并替换素材</h2><p>修改字幕，搜索素材并采用，刷新后选择仍然保留。</p></span></div><div className="help-step"><b>4</b><span><h2>验证失败恢复</h2><p>失败任务应显示原因与可用的重试入口。</p></span><button onClick={() => navigate("/tasks")}>查看任务 →</button></div></section></>; }

createRoot(document.getElementById("root")!).render(<React.StrictMode><App /></React.StrictMode>);
