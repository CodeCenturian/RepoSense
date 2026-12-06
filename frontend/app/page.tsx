"use client";

import { useState, useRef, useEffect } from "react";
import { fetchEventSource } from "@microsoft/fetch-event-source";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  ArrowDownRight, ArrowRight, ArrowUp, BookOpen, CircleAlert, Code2, ExternalLink,
  FileCode2, FolderGit2, Github, Layers3, LoaderCircle, RefreshCw, Search, Sparkles, Square,
} from "lucide-react";

import Navbar from "./components/Navbar";
import TracePanel from "./components/TracePanel";

export type TraceEvent = {
  type: string;
  node?: string;
  tool?: string;
  content?: string;
  message?: string;
  input?: string | object;
};

type Source = { path: string; url: string; snippet: string };
type Repository = { repo: string; files: number; indexed_at: string; limited: boolean; reused: boolean };

const DEMO_REPOS = [
  { repo: "CodeCenturian/Baskit", title: "Baskit", description: "Full-stack e-commerce", icon: Layers3 },
  { repo: "CodeCenturian/Low-latency-Order-Book-Engine", title: "Order Book Engine", description: "C++ price-time matching", icon: Code2 },
];

const PROMPTS = [
  "How is this project structured?",
  "Where does the app start?",
  "What are its main dependencies?",
  "How many stars does this repo have?",
];

function apiEndpoint(path: string) {
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);
  const configured = process.env.NEXT_PUBLIC_API_URL?.trim();
  if (!configured && !local) {
    throw new Error("The API URL is missing. Set NEXT_PUBLIC_API_URL in the Cloudflare build and redeploy.");
  }

  let origin: URL;
  try {
    origin = new URL(configured || "http://localhost:8000");
  } catch {
    throw new Error("NEXT_PUBLIC_API_URL must be an absolute backend URL.");
  }
  if (!local && (origin.protocol !== "https:" ||
      ["localhost", "127.0.0.1", "[::1]"].includes(origin.hostname))) {
    throw new Error("NEXT_PUBLIC_API_URL must point to the public HTTPS backend.");
  }
  return new URL(path, origin).href;
}

function requestError(error: unknown, fallback: string) {
  if (error instanceof TypeError) {
    return "Could not connect to the RepoSense API. Check that the backend is running and allows this site’s origin.";
  }
  return error instanceof Error ? error.message : fallback;
}

async function post<T>(url: string, body: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    throw new Error(typeof data?.detail === "string" ? data.detail : "The API is unavailable. Try again shortly.");
  }
  return data;
}

export type Turn = {
  role: "user" | "assistant";
  content: string;
  trace?: TraceEvent[];
  sources?: Source[];
  traceExpanded?: boolean;
  error?: string | null;
};

export default function Home() {
  const [repoUrl, setRepoUrl] = useState("");
  const [repository, setRepository] = useState<Repository | null>(null);
  const [indexing, setIndexing] = useState(false);
  const [repoError, setRepoError] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (turns.length > 0) messagesEndRef.current?.scrollIntoView({ block: "end" });
  }, [turns]);

  useEffect(() => {
    const textarea = textareaRef.current;
    if (textarea) {
      textarea.style.height = "auto";
      textarea.style.height = `${Math.min(textarea.scrollHeight, 160)}px`;
    }
  }, [question, repository]);

  const toggleTrace = (index: number) => {
    setTurns((prev) => {
      const updated = [...prev];
      updated[index] = { ...updated[index], traceExpanded: !updated[index].traceExpanded };
      return updated;
    });
  };

  const openRepository = async (url: string, refresh = false) => {
    if (!url.trim() || indexing || loading) return;
    setRepoUrl(url);
    setIndexing(true);
    setRepoError("");
    try {
      const opened = await post<Repository>(apiEndpoint("/api/repos"), { url, refresh });
      setRepository(opened);
      setTurns([]);
      setQuestion("");
    } catch (error) {
      setRepoError(requestError(error, "Repository import failed."));
    } finally {
      setIndexing(false);
    }
  };

  const runQuery = async () => {
    if (!repository || !question.trim() || loading || indexing) return;

    const userTurn: Turn = { role: "user", content: question.trim() };
    const assistantTurn: Turn = {
      role: "assistant", content: "", trace: [], traceExpanded: true,
    };
    const input = [...turns, userTurn];
    setTurns([...input, assistantTurn]);
    setQuestion("");
    setLoading(true);

    const controller = new AbortController();
    abortRef.current = controller;
    const messages = input.filter((turn) => turn.content && !turn.error).slice(-5)
      .map(({ role, content }) => ({ role, content: content.slice(0, 1600) }));

    const updateAnswer = (update: (turn: Turn) => Turn) => {
      if (abortRef.current !== controller) return;
      setTurns((current) => current.map((turn, index) => index === input.length ? update(turn) : turn));
    };
    try {
      let answered = false;
      await fetchEventSource(apiEndpoint("/api/repos/chat/stream"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ repo: repository.repo, messages }),
        signal: controller.signal,
        openWhenHidden: true,
        async onopen(response) {
          if (!response.ok || !response.headers.get("content-type")?.includes("text/event-stream")) {
            throw new Error("Live chat is unavailable. Try again shortly.");
          }
        },
        onmessage(event) {
          if (!event.data) return;
          if (event.event === "node_start") {
            const step: TraceEvent = JSON.parse(event.data);
            updateAnswer((turn) => ({ ...turn, trace: [...(turn.trace ?? []), step] }));
          } else if (event.event === "answer") {
            const result: { answer: string; sources: Source[] } = JSON.parse(event.data);
            answered = true;
            updateAnswer((turn) => ({ ...turn, content: result.answer, sources: result.sources }));
          } else if (event.event === "error") {
            const error: { message: string } = JSON.parse(event.data);
            throw new Error(error.message);
          }
        },
        onclose() {
          if (!answered) throw new Error("The connection closed before the answer arrived.");
        },
        onerror(error) { throw error; },
      });
      if (controller.signal.aborted) {
        updateAnswer((turn) => ({ ...turn, error: "Response stopped." }));
      }
    } catch (error) {
      updateAnswer((turn) => ({
        ...turn,
        error: controller.signal.aborted ? "Response stopped." :
          requestError(error, "Question failed."),
      }));
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null;
        setLoading(false);
      }
    }
  };

  return (
    <div className="app-shell">
      <Navbar />
      <main className={repository ? "workspace" : "landing"}>
        {!repository && (
          <section className="hero">
            <div>
              <h1>Get to know<br />any <em>codebase.</em></h1>
              <p>Open a public GitHub repo and ask how it works.<br className="desktop-break" /> Follow each answer back to the source.</p>
            </div>
            <div className="hero-art" aria-hidden="true">
              <div className="art-orbit art-orbit-outer" />
              <div className="art-orbit art-orbit-inner" />
              <Sparkles className="art-sparkle" size={31} strokeWidth={1.4} />
              <div className="art-panel">
                <div className="art-toolbar"><i /><i /><i /><span><Code2 size={15} /></span></div>
                <div className="art-files">
                  <span><FolderGit2 size={17} /> repository</span>
                  <span><FileCode2 size={15} /> src /</span>
                  <span><FileCode2 size={15} /> README.md</span>
                </div>
              </div>
              <div className="art-source"><span><BookOpen size={18} /></span><div><b>Source found</b><small>README.md</small></div><ArrowDownRight size={16} /></div>
            </div>
          </section>
        )}

        <form className="repo-picker" onSubmit={(event) => { event.preventDefault(); void openRepository(repoUrl); }}>
          <label htmlFor="repo-url">Public GitHub repository</label>
          <div className="repo-controls">
            <div className="repo-field">
              <Github size={19} aria-hidden="true" />
              <input id="repo-url" type="url" value={repoUrl} maxLength={250} autoComplete="off"
                onChange={(event) => setRepoUrl(event.target.value)} placeholder="https://github.com/owner/repo" />
            </div>
            <button className="button primary" disabled={indexing || loading || !repoUrl.trim()}>
              {indexing ? "Opening…" : "Open repo"} {indexing ? <LoaderCircle className="spin" size={16} /> : <ArrowRight size={16} />}
            </button>
            {repository && (
              <button className="button secondary" type="button" disabled={indexing || loading}
                onClick={() => void openRepository(`https://github.com/${repository.repo}`, true)}>
                <RefreshCw size={15} /> Refresh index
              </button>
            )}
          </div>
          {indexing && <p className="repo-status" role="status">Checking the index. A new import may take a moment.</p>}
          {repoError && <p className="feedback" role="alert"><CircleAlert size={16} /> {repoError}</p>}
        </form>

        {!repository ? (
          <section className="examples" aria-labelledby="examples-title">
            <h2 id="examples-title">Try an example</h2>
            <div className="example-grid">
              {DEMO_REPOS.map(({ repo, title, description, icon: Icon }) => (
                <button className="example-card" key={repo} type="button" disabled={indexing}
                  onClick={() => void openRepository(`https://github.com/${repo}`)}>
                  <span className="example-icon"><Icon size={20} /></span>
                  <span className="example-label"><strong>{title}</strong><small>{description}</small></span>
                  <ArrowRight className="example-arrow" size={17} />
                </button>
              ))}
            </div>
            <details className="saved-example">
              <summary><BookOpen size={16} /> Read a saved answer</summary>
              <h3>How did RepoSense’s original agent work?</h3>
              <p>The researcher gathers evidence, the analyst drafts an answer, and the fact-checker reviews it before the graph finishes.</p>
              <a href="https://github.com/CodeCenturian/RepoSense/blob/605754bdba2312e3f3db301d17d326d11e47aa90/backend/agents/graph_agent.py#L164-L174"
                target="_blank" rel="noreferrer">View the original LangGraph workflow <ExternalLink size={14} /></a>
            </details>
          </section>
        ) : (
          <section className="chat" aria-label="Repository chat">
            <header className="repo-heading">
              <span className="example-icon"><FolderGit2 size={22} /></span>
              <div>
                <h1>{repository.repo}</h1>
                <p>{repository.files} files · Indexed {new Date(repository.indexed_at).toLocaleDateString()}{repository.limited ? " · Limited snapshot" : ""}</p>
              </div>
            </header>

            {turns.length === 0 ? (
              <div className="chat-empty">
                <span className="example-icon"><Sparkles size={24} /></span>
                <h2>What would you like to know?</h2>
                <div className="prompts">
                  {PROMPTS.map((prompt) => (
                    <button key={prompt} type="button" disabled={indexing}
                      onClick={() => { setQuestion(prompt); textareaRef.current?.focus(); }}>
                      {prompt} <ArrowDownRight size={14} />
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="messages">
                {turns.map((turn, index) => (
                  <article key={index} className={turn.role === "user" ? "user-message" : "answer"}>
                    {turn.role === "user" ? turn.content : (
                      <>
                        <div className="answer-label"><Sparkles size={16} /> RepoSense</div>
                        {!!turn.trace?.length && (
                          <TracePanel trace={turn.trace} traceExpanded={!!turn.traceExpanded}
                            onToggle={() => toggleTrace(index)} isLoading={loading && index === turns.length - 1} failed={!!turn.error} />
                        )}
                        {turn.error && <p role="alert" className="feedback"><CircleAlert size={16} /> {turn.error}</p>}
                        {!turn.content && !turn.error && !turn.trace?.length && <p className="repo-status" role="status"><LoaderCircle className="spin" size={16} /> Starting repository workflow…</p>}
                        {turn.content && (
                          <div className="markdown">
                            <ReactMarkdown remarkPlugins={[remarkGfm]} components={{ img: () => null }}>{turn.content}</ReactMarkdown>
                          </div>
                        )}
                        {!!turn.sources?.length && (
                          <div className="sources">
                            <h3><BookOpen size={16} /> Sources</h3>
                            <ol>
                              {turn.sources.map((source, sourceIndex) => (
                                <li key={source.url}>
                                  <a href={source.url} target="_blank" rel="noreferrer">
                                    <span>{sourceIndex + 1}</span><FileCode2 size={16} /><b>{source.path}</b><ExternalLink size={14} />
                                  </a>
                                  <details>
                                    <summary>View excerpt</summary>
                                    <pre>{source.snippet}</pre>
                                  </details>
                                </li>
                              ))}
                            </ol>
                          </div>
                        )}
                      </>
                    )}
                  </article>
                ))}
                <div ref={messagesEndRef} />
              </div>
            )}

            <form className="composer" onSubmit={(event) => { event.preventDefault(); void runQuery(); }}>
              <Search size={20} aria-hidden="true" />
              <textarea ref={textareaRef} rows={1} value={question} maxLength={1600} disabled={indexing}
                placeholder={turns.length ? "Ask a follow-up question…" : "Ask a question about this repo…"}
                aria-label="Repository question"
                onChange={(event) => setQuestion(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    void runQuery();
                  }
                }}
              />
              {loading ? (
                <button className="send stop" type="button" aria-label="Stop response" onClick={() => abortRef.current?.abort()}><Square size={17} /></button>
              ) : (
                <button className="send" aria-label="Send question" disabled={!question.trim() || indexing}><ArrowUp size={21} /></button>
              )}
            </form>
          </section>
        )}
      </main>
    </div>
  );
}
