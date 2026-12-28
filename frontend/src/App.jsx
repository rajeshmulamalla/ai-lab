import { useEffect, useRef, useState } from "react";
import { askQuestion, checkHealth } from "./api.js";
import MessageBubble from "./components/MessageBubble.jsx";
import SettingsModal from "./components/SettingsModal.jsx";

const STARTER_PROMPTS = [
  "Summarize the main topics in the knowledge base.",
  "What warranty or SLA terms are mentioned?",
  "List any key deadlines or configuration requirements.",
];

const SECRET_KEY = "ai_lab_webhook_secret";
const BASE_URL_KEY = "ai_lab_api_base_url";

export default function App() {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState("checking"); // "online" | "offline" | "checking"
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [secret, setSecret] = useState(() => sessionStorage.getItem(SECRET_KEY) || "");
  const [baseUrl, setBaseUrl] = useState(() => sessionStorage.getItem(BASE_URL_KEY) || "");

  const endRef = useRef(null);
  const textareaRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  useEffect(() => {
    let active = true;
    setStatus("checking");
    checkHealth(baseUrl)
      .then(() => {
        if (active) setStatus("online");
      })
      .catch(() => {
        if (active) setStatus("offline");
      });
    return () => {
      active = false;
    };
  }, [baseUrl]);

  function handleSaveSettings({ secret: nextSecret, baseUrl: nextBaseUrl }) {
    setSecret(nextSecret);
    setBaseUrl(nextBaseUrl);
    if (nextSecret) {
      sessionStorage.setItem(SECRET_KEY, nextSecret);
    } else {
      sessionStorage.removeItem(SECRET_KEY);
    }
    if (nextBaseUrl) {
      sessionStorage.setItem(BASE_URL_KEY, nextBaseUrl);
    } else {
      sessionStorage.removeItem(BASE_URL_KEY);
    }
  }

  async function sendMessage(text) {
    const question = text.trim();
    if (!question || loading) return;

    if (!secret) {
      setSettingsOpen(true);
      return;
    }

    setInput("");
    setMessages((prev) => [...prev, { id: crypto.randomUUID(), role: "user", content: question }]);
    setLoading(true);

    try {
      const data = await askQuestion({ baseUrl, secret, question });
      setMessages((prev) => [
        ...prev,
        {
          id: crypto.randomUUID(),
          role: "assistant",
          content: data.answer || "No answer returned.",
          citations: data.citations || [],
        },
      ]);
      setStatus("online");
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: crypto.randomUUID(),
          role: "assistant",
          content: err.message || "Something went wrong while calling /ask.",
          isError: true,
        },
      ]);
    } finally {
      setLoading(false);
      textareaRef.current?.focus();
    }
  }

  function handleKeyDown(e) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage(input);
    }
  }

  return (
    <div className="app">
      <header className="header">
        <div className="header__brand">
          <div className="logo">AL</div>
          <div>
            <h1>ai-lab RAG Assistant</h1>
            <p className="header__subtitle">Agentic search &amp; cited answers over S3 documents</p>
          </div>
        </div>
        <div className="header__actions">
          <span className={`status-pill status-pill--${status}`}>
            <span className="status-dot" />
            {status === "online" ? "Connected" : status === "offline" ? "Backend offline" : "Checking..."}
          </span>
          {messages.length > 0 && (
            <button type="button" className="btn btn--ghost" onClick={() => setMessages([])}>
              Clear
            </button>
          )}
          <button type="button" className="btn btn--ghost" onClick={() => setSettingsOpen(true)}>
            {secret ? "Settings" : "Set API Secret"}
          </button>
        </div>
      </header>

      <main className="chat">
        {messages.length === 0 ? (
          <section className="empty-state">
            <h2>Ask your knowledge base</h2>
            <p>
              Answers are grounded in your ingested S3 documents and include inline{" "}
              <code>[filename#chunk]</code> citations.
            </p>
            {!secret && (
              <div className="notice">
                Set your <code>X-Webhook-Secret</code> in{" "}
                <button type="button" className="link-btn" onClick={() => setSettingsOpen(true)}>
                  Settings
                </button>{" "}
                to start chatting.
              </div>
            )}
            <div className="starter-grid">
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  className="starter-card"
                  onClick={() => sendMessage(prompt)}
                >
                  {prompt}
                </button>
              ))}
            </div>
          </section>
        ) : (
          <div className="messages">
            {messages.map((m) => (
              <MessageBubble key={m.id} message={m} />
            ))}
            {loading && (
              <div className="message-row message-row--assistant">
                <div className="avatar avatar--assistant">AI</div>
                <div className="bubble bubble--assistant typing">
                  <span />
                  <span />
                  <span />
                </div>
              </div>
            )}
            <div ref={endRef} />
          </div>
        )}
      </main>

      <footer className="composer-wrap">
        <form
          className="composer"
          onSubmit={(e) => {
            e.preventDefault();
            sendMessage(input);
          }}
        >
          <textarea
            ref={textareaRef}
            rows={1}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask a question about your documents... (Enter to send, Shift+Enter for newline)"
            disabled={loading}
          />
          <button
            type="submit"
            className="btn btn--primary"
            disabled={loading || !input.trim()}
          >
            {loading ? "Thinking..." : "Send"}
          </button>
        </form>
      </footer>

      {settingsOpen && (
        <SettingsModal
          secret={secret}
          baseUrl={baseUrl}
          onSave={handleSaveSettings}
          onClose={() => setSettingsOpen(false)}
        />
      )}
    </div>
  );
}
