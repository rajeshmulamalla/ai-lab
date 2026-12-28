const CITATION_PATTERN = /(\[[^\[\]]+#\d+\])/g;

function renderWithCitations(text) {
  const parts = String(text || "").split(CITATION_PATTERN);
  return parts.map((part, idx) => {
    if (CITATION_PATTERN.test(part)) {
      CITATION_PATTERN.lastIndex = 0;
      return (
        <span key={idx} className="inline-citation" title={`Source ${part}`}>
          {part}
        </span>
      );
    }
    return part;
  });
}

export default function MessageBubble({ message }) {
  const isUser = message.role === "user";
  const citations = message.citations || [];

  return (
    <div className={`message-row ${isUser ? "message-row--user" : "message-row--assistant"}`}>
      <div className={`avatar ${isUser ? "avatar--user" : "avatar--assistant"}`}>
        {isUser ? "You" : "AI"}
      </div>
      <div className={`bubble ${isUser ? "bubble--user" : "bubble--assistant"} ${message.isError ? "bubble--error" : ""}`}>
        <div className="bubble__content">
          {isUser ? message.content : renderWithCitations(message.content)}
        </div>

        {!isUser && citations.length > 0 && (
          <div className="citations">
            <div className="citations__label">Sources</div>
            <div className="citations__list">
              {citations.map((c, idx) => (
                <span
                  key={`${c.s3_key || c.filename}-${c.chunk_index}-${idx}`}
                  className="citation-chip"
                  title={c.s3_key ? `${c.s3_key} (distance: ${c.score})` : `chunk ${c.chunk_index}`}
                >
                  <span className="citation-chip__name">
                    {c.filename}#{c.chunk_index}
                  </span>
                  {typeof c.score === "number" && (
                    <span className="citation-chip__score">{c.score.toFixed(3)}</span>
                  )}
                </span>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
