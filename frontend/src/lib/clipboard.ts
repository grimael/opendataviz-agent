/** Clipboard helpers with a fallback for non-secure contexts or old browsers. */

export async function copyText(text: string): Promise<boolean> {
  if (!text) return false;

  // Preferred path: async Clipboard API (HTTPS/localhost, recent browsers).
  try {
    if (
      typeof navigator !== "undefined" &&
      navigator.clipboard &&
      typeof navigator.clipboard.writeText === "function"
    ) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Permission denied or document unfocused: fall through to execCommand.
  }

  // Fallback: temporary off-screen textarea + execCommand("copy").
  try {
    if (typeof document === "undefined") return false;
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.top = "0";
    textarea.style.left = "-9999px";
    textarea.style.opacity = "0";
    textarea.style.pointerEvents = "none";
    const host = document.body ?? document.documentElement;
    if (!host) return false;
    host.appendChild(textarea);
    textarea.focus();
    textarea.select();
    textarea.setSelectionRange(0, text.length);
    const ok = document.execCommand("copy");
    textarea.remove();
    return ok;
  } catch {
    return false;
  }
}
