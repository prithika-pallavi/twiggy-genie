import { useEffect, useRef, useState } from "react";
import { ArrowUp, Mic, Square, Volume2, VolumeX } from "lucide-react";
import type { useVoice } from "../useVoice";

export function Composer({ busy, onSend, voice }: { busy: boolean; onSend: (text: string) => void; voice: ReturnType<typeof useVoice> }) {
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    // Grow with the text, up to a few lines.
    if (!box.current) return;
    box.current.style.height = "auto";
    box.current.style.height = `${Math.min(box.current.scrollHeight, 132)}px`;
  }, [text]);

  const send = () => {
    if (!text.trim() || busy) return;
    onSend(text);
    setText("");
  };

  return (
    <div className="composer-area">
      {voice.problem && (
        <p className="composer-note" role="alert">
          {voice.problem}
        </p>
      )}
      <form
        className={`composer ${voice.listening ? "listening" : ""}`}
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
      >
        <textarea
          ref={box}
          rows={1}
          maxLength={500}
          value={voice.listening ? voice.draft : text}
          readOnly={voice.listening}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              send();
            }
          }}
          placeholder={voice.listening ? "Listening" : "What would you like to eat?"}
          aria-label="Message to Genie"
        />
        <button type="button" className="round" onClick={voice.listen} aria-label={voice.listening ? "Stop listening" : "Order by voice"} title="Order by voice">
          {voice.listening ? <Square size={18} fill="currentColor" /> : <Mic size={20} />}
        </button>
        <button type="submit" className="round send" disabled={busy || !text.trim()} aria-label="Send">
          <ArrowUp size={21} strokeWidth={2.6} />
        </button>
      </form>
      <div className="composer-tools">
        <span role="group" aria-label="Voice language">
          Speak
          <button aria-pressed={voice.language === "en-IN"} onClick={() => voice.setLanguage("en-IN")}>
            English
          </button>
          <button aria-pressed={voice.language === "hi-IN"} onClick={() => voice.setLanguage("hi-IN")} lang="hi">
            हिन्दी
          </button>
        </span>
        <button aria-pressed={voice.speaks} onClick={voice.toggleSpeech}>
          {voice.speaks ? <Volume2 size={16} /> : <VolumeX size={16} />}
          {voice.speaks ? "Reading replies aloud" : "Read replies aloud"}
        </button>
      </div>
    </div>
  );
}
