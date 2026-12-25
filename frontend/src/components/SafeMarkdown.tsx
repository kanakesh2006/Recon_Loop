import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

// Model output can quote uploaded data. An image or link in it could be planted there to
// leak data to another site, so neither is ever rendered.
const BLOCKED_ELEMENTS = ["img", "a"];

export default function SafeMarkdown({ children }: { children: string }) {
  return (
    <div className="markdown">
      <Markdown remarkPlugins={[remarkGfm]} disallowedElements={BLOCKED_ELEMENTS} unwrapDisallowed>
        {children}
      </Markdown>
    </div>
  );
}
