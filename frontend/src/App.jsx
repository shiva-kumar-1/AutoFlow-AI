
import { useEffect, useState, useCallback } from "react";
import axios from "axios";
import {
  Activity, Bot, CheckCircle2, CircleAlert,
  Clock3, Code2, ExternalLink, FileText,
  History, Loader2, Play, RefreshCw,
  Server, Workflow, Zap, Globe, Terminal,
} from "lucide-react";
import "./App.css";

const API = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000",
  timeout: 180000,
});

const DEMO_MODE =
  import.meta.env.VITE_DEMO_MODE === "true";

function App() {
  const [unlocked, setUnlocked] = useState(!DEMO_MODE);
  const [accessCode, setAccessCode] = useState("");
  const [authError, setAuthError] = useState("");
  const [checking, setChecking] = useState(false);

  const unlockDashboard = async (event) => {
    event.preventDefault();

    if (!accessCode.trim() || checking) return;

    setChecking(true);
    setAuthError("");

    try {
      await API.get("/api/tasks?limit=1", {
        headers: {
          "X-Demo-Code": accessCode.trim()
        }
      });

      API.defaults.headers.common["X-Demo-Code"] =
        accessCode.trim();

      setAccessCode("");
      setUnlocked(true);
    } catch (err) {
      if (err.response?.status === 401) {
        setAuthError("Invalid demo access code.");
      } else {
        setAuthError(
          "Unable to connect. The server may be starting. Please try again."
        );
      }
    } finally {
      setChecking(false);
    }
  };

  if (!unlocked) {
    return (
      <div className="demo-login-page">
        <div className="demo-login-card">
          <div className="demo-login-icon">
            <Workflow size={30} />
          </div>

          <h1>AutoFlow AI</h1>

          <p className="demo-login-subtitle">
            Intelligent Browser & Workflow Automation
          </p>

          <h2>Access AutoFlow AI</h2>

          <p className="muted">
            Enter your demo access code to explore
            the automation dashboard.
          </p>

          <form onSubmit={unlockDashboard}>
            <label htmlFor="demo-code">
              DEMO ACCESS CODE
            </label>

            <input
              id="demo-code"
              className="demo-code-input"
              type="password"
              value={accessCode}
              onChange={e => setAccessCode(e.target.value)}
              placeholder="Enter your access code"
              autoComplete="off"
              maxLength={256}
              required
              disabled={checking}
            />

            <button
              className="execute-btn demo-unlock-btn"
              type="submit"
              disabled={checking || !accessCode.trim()}
            >
              {checking ? (
                <>
                  <Loader2 size={17} className="spin" />
                  Connecting...
                </>
              ) : (
                "Unlock dashboard"
              )}
            </button>
          </form>

          {authError && (
            <div className="error-message">
              <CircleAlert size={17} />
              {authError}
            </div>
          )}

          <p className="demo-login-footer">
            Secure demonstration environment
          </p>
        </div>
      </div>
    );
  }

  return <Dashboard />;
}

function Dashboard() {
  const [health, setHealth] = useState(null);
  const [tasks, setTasks] = useState([]);
  const [logs, setLogs] = useState([]);
  const [instruction, setInstruction] = useState("");
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);

  const [selectedTask, setSelectedTask] = useState(null);
  const [detailsLoading, setDetailsLoading] = useState(false);

  const loadDashboard = useCallback(async () => {
    setRefreshing(true);

    const [healthResponse, tasksResponse, logsResponse] =
      await Promise.allSettled([
        API.get("/health"),
        API.get("/api/tasks?limit=10"),
        API.get("/api/logs?limit=20"),
      ]);

    if (healthResponse.status === "fulfilled") {
      setHealth(healthResponse.value.data);
    } else {
      setHealth(null);
    }

    if (tasksResponse.status === "fulfilled") {
      setTasks(tasksResponse.value.data.tasks || []);
    }

    if (logsResponse.status === "fulfilled") {
      setLogs(logsResponse.value.data.logs || []);
    }

    setRefreshing(false);
  }, []);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);


  const openTaskDetails = async (taskId) => {
  setDetailsLoading(true);
  setSelectedTask(null);
  setError("");

  try {
  const response = await API.get(`/api/tasks/${taskId}`);
    setSelectedTask(response.data);
  } catch (err) {
    setError(
      err.response?.data?.detail || "Unable to retrieve task details."
    );
  } finally {
    setDetailsLoading(false);
  }
};
  const executeTask = async (event) => {
    event.preventDefault();

    if (instruction.trim().length < 5) {
      setError("Please enter an instruction with at least 5 characters.");
      return;
    }

    setLoading(true);
    setError("");
    setResult(null);

    try {
      const response = await API.post("/api/tasks", {
        instruction: instruction.trim(),
      });

      setResult(response.data);
      setInstruction("");
      await loadDashboard();
    } catch (err) {
      setError(
        err.response?.data?.detail ||
        err.message ||
        "Automation failed. Check your backend."
      );
    } finally {
      setLoading(false);
    }
  };

  const completed = tasks.filter(t => t.status === "completed").length;
  const failed = tasks.filter(t => t.status === "failed").length;

  const formatDate = (value) => {
  if (!value) return "—";

  // MongoDB timestamps without a timezone are UTC.
  const timestamp = /(?:Z|[+-]\d{2}:\d{2})$/i.test(value)
    ? value
    : `${value}Z`;

  return new Date(timestamp).toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: true,
  });
};

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon"><Workflow size={23} /></div>
          <div>
            <h2>AutoFlow<span> AI</span></h2>
            <small>INTELLIGENT AUTOMATION</small>
          </div>
        </div>

        <div className="side-label">WORKSPACE</div>

<button className="nav-item active" onClick={() => {
  document.getElementById("dashboard")?.scrollIntoView({ behavior: "smooth" });
}}>
  <Activity size={18} /> Dashboard
</button>

<button className="nav-item" onClick={() => {
  document.getElementById("task-history")?.scrollIntoView({ behavior: "smooth" });
}}>
  <History size={18} /> Task history
</button>

<button className="nav-item" onClick={() => {
  document.getElementById("execution-logs")?.scrollIntoView({ behavior: "smooth" });
}}>
  <Terminal size={18} /> Execution logs
</button>
        <div className="sidebar-bottom">
          <div className="backend-card">
            <div className="backend-heading">
              <Server size={17} /> Backend status
            </div>
            <div className="backend-status">
              <span className={`status-dot ${health ? "online" : "offline"}`} />
              {health ? "Connected" : "Disconnected"}
            </div>
            <small>{DEMO_MODE ? "FastAPI - Cloud" : "FastAPI - Port 8000"}</small>
          </div>
          <div className="version">AUTOFLOW AI · VERSION 1.0.0</div>
        </div>
      </aside>

      <main className="main-content" id="dashboard">
        {DEMO_MODE && (
          <div className="demo-session-bar">
            <span>Authenticated demo session</span>
            <button
              className="text-btn"
              onClick={() => window.location.reload()}
            >
              Lock dashboard
            </button>
          </div>
        )}

        <header className="topbar">
          <div>
            <div className="breadcrumb">Workspace / Dashboard</div>
            <h1>Automation Dashboard</h1>
          </div>
          <button className="refresh-btn" onClick={loadDashboard} disabled={refreshing}>
            <RefreshCw size={16} className={refreshing ? "spin" : ""} />
            Refresh
          </button>
        </header>

        <section className="welcome">
          <div>
            <div className="eyebrow"><Zap size={14} /> AI-POWERED WORKFLOW AUTOMATION</div>
            <h2>Turn instructions into <span>action.</span></h2>
            <p>Describe what you want to automate. AutoFlow AI plans and executes browser workflows for you.</p>
          </div>
          <div className="welcome-art"><Bot size={76} strokeWidth={1.1} /></div>
        </section>

        <section className="stats-grid">
          <Stat icon={<Workflow />} label="Total tasks" value={tasks.length} />
          <Stat icon={<CheckCircle2 />} label="Completed" value={completed} color="green" />
          <Stat icon={<CircleAlert />} label="Failed" value={failed} color="red" />
          <Stat icon={<FileText />} label="Log events" value={logs.length} />
        </section>

        <section className="section-card automation-card">
          <div className="section-heading">
            <div>
              <div className="section-icon"><Bot size={19} /></div>
              <h3>Create automation</h3>
            </div>
            <span className="ai-tag">GEMINI AI</span>
          </div>

          <p className="muted">Describe your browser task in natural language.</p>

          <form onSubmit={executeTask}>
            <label htmlFor="instruction">YOUR INSTRUCTION</label>
            <textarea
              id="instruction"
              value={instruction}
              onChange={e => setInstruction(e.target.value)}
              placeholder="Example: Open https://example.com, extract the page title, main text and all available links."
              maxLength={1500}
              disabled={loading}
            />
            <div className="form-footer">
              <span>{instruction.length}/1500 characters</span>
              <button className="execute-btn" type="submit" disabled={loading}>
                {loading ? <><Loader2 size={17} className="spin" /> Executing...</> :
                  <><Play size={16} fill="currentColor" /> Execute automation</>}
              </button>
            </div>
          </form>

          {error && <div className="error-message"><CircleAlert size={17} /> {error}</div>}

          {loading && (
            <div className="loading-message">
              <Loader2 className="spin" size={19} />
              Gemini is planning your task and Playwright is executing it. Please wait...
            </div>
          )}
        </section>

        {result && (
          <section className="section-card result-card">
            <div className="section-heading">
              <div><div className="section-icon success-icon"><CheckCircle2 size={19}/></div><h3>Latest execution result</h3></div>
              <Status value={result.status} />
            </div>
            <p className="muted">{result.goal}</p>
            <div className="result-meta">Task ID: {result.task_id}</div>

            <h4>Generated action plan</h4>
            {result.generated_actions?.map((action, i) => (
              <div className="action-row" key={i}>
                <span className="step-number">{i + 1}</span>
                <code>{action.type}</code>
                <Status value="completed" />
              </div>
            ))}

            <h4>Execution results</h4>
            {result.execution_results?.map((item, i) => (
              <div className="execution-row" key={i}>
                <div className="execution-top">
                  <strong>{item.step}. {item.action}</strong>
                  <Status value={item.status} />
                </div>
                <pre>{typeof item.data === "string"
                  ? item.data
                  : JSON.stringify(item.data, null, 2)}
                </pre>
                {item.error && <p className="error-text">{item.error}</p>}
              </div>
            ))}
          </section>
        )}


{detailsLoading && (
  <section className="section-card">
    <Loader2 className="spin" size={20} />
    Loading task details...
  </section>
)}

{selectedTask && (
  <section className="section-card detail-panel">
    <div className="section-heading">
      <div>
        <div className="section-icon">
          <FileText size={19} />
        </div>
        <h3>Task details</h3>
      </div>

      <button
        className="text-btn"
        onClick={() => setSelectedTask(null)}
      >
        Close ✕
      </button>
    </div>

    <Status value={selectedTask.status} />

    <p className="muted">{selectedTask.instruction}</p>

    <div className="result-meta">
      Task ID: {selectedTask.task_id}
    </div>

    <div className="detail-dates">
      <p>Created: {formatDate(selectedTask.created_at)}</p>
      <p>Completed: {formatDate(selectedTask.completed_at)}</p>
    </div>

    <h4>AI-generated action plan</h4>

    {selectedTask.generated_actions?.map((action, index) => (
      <div className="action-row" key={index}>
        <span className="step-number">{index + 1}</span>
        <code>{action.type}</code>
      </div>
    ))}

    <h4>Browser execution results</h4>

    {selectedTask.execution_results?.map((item, index) => (
      <div className="execution-row" key={index}>
        <div className="execution-top">
          <strong>
            {item.step}. {item.action}
          </strong>
          <Status value={item.status} />
        </div>

        <pre>
          {item.error
            ? item.error
            : typeof item.data === "string"
              ? item.data
              : JSON.stringify(item.data, null, 2)}
        </pre>
      </div>
    ))}
  </section>
)}

        <section className="section-card" id="task-history">
          <div className="section-heading">
            <div><div className="section-icon"><History size={19}/></div><h3>Recent tasks</h3></div>
            <button className="text-btn" onClick={loadDashboard}>View latest <ExternalLink size={14}/></button>
          </div>

          {tasks.length === 0 ? <Empty text="No automation tasks found yet." /> : (
            <div className="table-wrap">
              <table>
                <thead><tr><th>INSTRUCTION</th><th>STATUS</th><th>CREATED</th></tr></thead>
                <tbody>
                  {tasks.map(task => (
                   <tr
  key={task.task_id}
  className="clickable-row"
  onClick={() => openTaskDetails(task.task_id)}
>
                      <td>
                        <div className="task-name">{task.goal || task.instruction}</div>
                        <small className="task-id">{task.task_id}</small>
                      </td>
                      <td><Status value={task.status}/></td>
                      <td className="date-cell">{formatDate(task.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="section-card" id="execution-logs">
          <div className="section-heading">
            <div><div className="section-icon"><Terminal size={19}/></div><h3>Execution activity</h3></div>
          </div>
          {logs.length === 0 ? <Empty text="No execution logs available."/> : (
            <div className="logs-list">
              {logs.slice(0, 10).map((log, i) => (
                <div className="log-row" key={`${log.task_id}-${log.status}-${i}`}>
                  <div className="log-icon"><Clock3 size={16}/></div>
                  <div className="log-content">
                    <strong>{log.message}</strong>
                    <small>{log.task_id} · {formatDate(log.created_at)}</small>
                  </div>
                  <Status value={log.status}/>
                </div>
              ))}
            </div>
          )}
        </section>

        <footer>
          <span>AutoFlow AI · Intelligent Browser & Workflow Automation</span>
          <span><Globe size={13}/> {health ? "API connected" : "API unavailable"}</span>
        </footer>
      </main>
    </div>
  );
}

function Stat({ icon, label, value, color }) {
  return (
    <div className="stat-card">
      <div className={`stat-icon ${color || ""}`}>{icon}</div>
      <div><strong>{value}</strong><span>{label}</span></div>
    </div>
  );
}

function Status({ value }) {
  const status = (value || "unknown").toLowerCase();
  return <span className={`status-badge ${status}`}>{status}</span>;
}

function Empty({ text }) {
  return <div className="empty-state">{text}</div>;
}

export default App;
