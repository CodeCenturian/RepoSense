"use client";

import { useState, useRef, useEffect } from "react";
import { fetchEventSource } from "@microsoft/fetch-event-source";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

export type TraceEvent = {
  type: string;
  node?: string;
  tool?: string;
  content?: string;
  message?: string;
  input?: string | object;
};

// Represents a single back-and-forth in the chat
export type Turn = {
  role: "user" | "assistant";
  content: string;
  trace?: TraceEvent[];
  traceExpanded?: boolean;
  error?: string | null;
};

export default function Home() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

  // Auto-scroll to bottom when new messages/tokens arrive
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: loading ? "auto" : "smooth" });
  }, [turns]);

  const stopQuery = () => {
    if (abortRef.current) {
      abortRef.current.abort();
      setLoading(false);
    }
  };

  const toggleTrace = (index: number) => {
    setTurns((prev) => {
      const updated = [...prev];
      updated[index] = { ...updated[index], traceExpanded: !updated[index].traceExpanded };
      return updated;
    });
  };

  const runQuery = async () => {
    if (!question.trim() || loading) return;

    // Create the new turns immediately
    const userTurn: Turn = { role: "user", content: question };
    const assistantTurn: Turn = { role: "assistant", content: "", trace: [], traceExpanded: true };

    const newTurns = [...turns, userTurn, assistantTurn];
    setTurns(newTurns);
    setQuestion("");
    setLoading(true);

    const controller = new AbortController();
    abortRef.current = controller;

    // Map all history to send to the backend
    const historyToSend = newTurns
      .filter((t) => t.content !== "" || t.role === "user")
      .map((t) => ({ role: t.role, content: t.content }));

    try {
      await fetchEventSource(`${API_URL}/api/chat/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: historyToSend }), // Sending history array
        signal: controller.signal,

        onmessage(ev) {
          if (!ev.data) return;

          let data: TraceEvent;
          try {
            data = JSON.parse(ev.data);
          } catch (err) {
            return;
          }

          setTurns((prev) => {
            const lastIndex = prev.length - 1;
            const lastTurn = prev[lastIndex];
            let updatedTurn = { ...lastTurn }; // new object, don't mutate the original

            if (data.type === "token") {
              updatedTurn.content = updatedTurn.content + (data.content ?? "");
            } else if (["node_start", "tool_start", "tool_end"].includes(data.type)) {
              updatedTurn.trace = [...(updatedTurn.trace || []), data];
            } else if (data.type === "done") {
              updatedTurn.traceExpanded = false;
              setLoading(false);
            } else if (data.type === "error") {
              updatedTurn.error = data.message || "An error occurred.";
              setLoading(false);
            }

            const updated = [...prev];
            updated[lastIndex] = updatedTurn; // replace with the new object, not mutate old one
            return updated;
          });
      },

        onerror(err) {
          setTurns((prev) => {
            const updated = [...prev];
            updated[updated.length - 1].error = "Connection lost or server error.";
            return updated;
          });
          setLoading(false);
          throw err;
        },
      });
    } catch (err: any) {
      if (err.name === 'AbortError') {
        console.log("Stream stopped by user");
      }
    }
  };

  return (
    <main className="min-h-screen bg-[#0A0A0F] text-slate-200 font-sans flex flex-col">
      <div className="max-w-4xl mx-auto w-full p-8 flex-1 flex flex-col">

        <h1 className="text-3xl font-bold mb-8 text-emerald-400 font-mono tracking-tight text-center">
          RepoSense
        </h1>

        {/* Chat History Area */}
        <div className="flex-1 space-y-8 mb-8">
          {turns.map((turn, i) => (
            <div key={i} className={`flex flex-col ${turn.role === "user" ? "items-end" : "items-start"}`}>

              {/* User Bubble */}
              {turn.role === "user" && (
                <div className="bg-[#1C1C2E] border border-[#2D2D4E] px-5 py-3 rounded-2xl rounded-tr-sm text-slate-200 max-w-[85%] shadow-sm">
                  {turn.content}
                </div>
              )}

              {/* Assistant Bubble & Trace Panel */}
              {turn.role === "assistant" && (
                <div className="max-w-[100%] w-full flex flex-col gap-3">

                  {/* Collapsible Trace Panel */}
                  {turn.trace && turn.trace.length > 0 && (
                    <div className="bg-[#1C1C2E]/60 border border-[#2D2D4E] rounded-xl overflow-hidden w-full max-w-xl">
                      <button
                        onClick={() => toggleTrace(i)}
                        className="w-full text-left px-4 py-2.5 text-sm font-medium text-slate-400 hover:text-slate-200 flex items-center justify-between transition-colors bg-[#1C1C2E]"
                      >
                        <span className="flex items-center gap-2">
                          <span className={`text-emerald-400 transition-transform ${turn.traceExpanded ? "rotate-90" : ""}`}>
                            ▶
                          </span>
                          Activity Log ({turn.trace.length} steps)
                          {loading && i === turns.length - 1 && <span className="animate-pulse text-emerald-400">...</span>}
                        </span>
                      </button>

                      {turn.traceExpanded && (
                        <div className="p-4 space-y-2 text-sm text-slate-400 max-h-64 overflow-y-auto border-t border-[#2D2D4E]">
                          {turn.trace.map((t, j) => (
                            <div key={j}>
                              {t.type === "node_start" && <span className="text-blue-400 font-medium">→ {t.node}</span>}
                              {t.type === "tool_start" && (
                                <div className="text-yellow-400">
                                  🔧 {t.tool}
                                  {t.input && (
                                    <div className="text-slate-500 text-xs ml-4 mt-1 bg-black/20 p-2 rounded font-mono break-all">
                                      {typeof t.input === "string" ? t.input : JSON.stringify(t.input)}
                                    </div>
                                  )}
                                </div>
                              )}
                              {t.type === "tool_end" && <span className="text-emerald-400"> ✓ {t.tool} finished</span>}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Assistant Markdown Answer */}
                  <div className="bg-transparent text-slate-300 w-full pt-2">
                    {turn.error && (
                      <div className="bg-red-900/30 border border-red-500 text-red-200 p-4 rounded-xl text-sm font-mono mb-4 inline-block">
                        🚨 <strong>Error:</strong> {turn.error}
                      </div>
                    )}

                    {!turn.content && loading && i === turns.length - 1 && !turn.error ? (
                      <span className="text-slate-500 font-mono text-sm animate-pulse flex items-center h-8">Generating response...</span>
                    ) : (
                      <div className="text-sm md:text-base leading-relaxed">
                        <ReactMarkdown
                          remarkPlugins={[remarkGfm]}
                          components={{
                            p: ({ node, ...props }) => <p className="mb-4" {...props} />,
                            ul: ({ node, ...props }) => <ul className="list-disc pl-6 mb-4 marker:text-emerald-400" {...props} />,
                            ol: ({ node, ...props }) => <ol className="list-decimal pl-6 mb-4 marker:text-emerald-400" {...props} />,
                            h1: ({ node, ...props }) => <h1 className="text-2xl font-bold mb-3 mt-5 text-emerald-400" {...props} />,
                            h2: ({ node, ...props }) => <h2 className="text-xl font-bold mb-3 mt-5 text-emerald-300" {...props} />,
                            h3: ({ node, ...props }) => <h3 className="text-lg font-bold mb-2 mt-4 text-emerald-200" {...props} />,
                            a: ({ node, ...props }) => <a className="text-blue-400 hover:underline" {...props} />,
                            code: ({ node, ...props }) => <code className="bg-black/40 px-1.5 py-0.5 rounded text-emerald-200 font-mono text-sm border border-emerald-900/30" {...props} />,
                            strong: ({ node, ...props }) => <strong className="text-slate-100 font-semibold" {...props} />,
                          }}
                        >
                          {turn.content}
                        </ReactMarkdown>
                        {loading && i === turns.length - 1 && <span className="animate-pulse text-emerald-400 ml-1">█</span>}
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          ))}
          <div ref={messagesEndRef} />
        </div>
      </div>

      {/* Sticky Input Footer */}
      <div className="sticky bottom-0 bg-[#0A0A0F]/90 backdrop-blur-md border-t border-[#2D2D4E]/50 p-6">
        <div className="max-w-4xl mx-auto flex gap-3">
          <input
            className="flex-1 bg-[#1C1C2E] border border-[#2D2D4E] rounded-xl px-5 py-3 text-slate-200 placeholder-slate-500 focus:outline-none focus:border-emerald-400 focus:ring-1 focus:ring-emerald-400 transition-all shadow-sm"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && runQuery()}
            placeholder={turns.length > 0 ? "Ask a follow-up..." : "Ask about a repo..."}
          />
          {loading ? (
            <button
              onClick={stopQuery}
              className="bg-red-500/20 text-red-400 border border-red-500/50 font-semibold px-6 py-3 rounded-xl hover:bg-red-500/30 transition-colors"
            >
              Stop
            </button>
          ) : (
            <button
              onClick={runQuery}
              disabled={!question.trim()}
              className="bg-emerald-400 text-black font-semibold px-8 py-3 rounded-xl disabled:opacity-40 disabled:cursor-not-allowed hover:bg-emerald-300 transition-colors shadow-sm"
            >
              Ask
            </button>
          )}
        </div>
      </div>
    </main>
  );
}