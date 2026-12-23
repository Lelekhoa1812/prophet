// How a picture in model output may load. Remote addresses wait for the person to press "Load image", so a web page the
// model names does not get a request from this browser until then. Pictures from this console's own API, and data or
// blob pictures, load at once. Any other scheme is not loaded.
export type ImageSource =
  | { kind: "local"; src: string }
  | { kind: "data"; src: string }
  | { kind: "remote"; src: string; host: string }
  | { kind: "none" };

export function imageSource(raw: string): ImageSource {
  const src = raw.trim();
  if (src === "") return { kind: "none" };
  if (/^data:image\//i.test(src)) return { kind: "data", src };
  if (/^blob:/i.test(src)) return { kind: "local", src };
  // A leading "//" is another site, not this one, so it is checked before the path rule.
  if (src.startsWith("//")) return remote(`https:${src}`);
  if (src.startsWith("/api/") && !src.includes("\\")) return { kind: "local", src };
  if (/^https?:\/\//i.test(src)) return remote(src);
  return { kind: "none" };
}

function remote(src: string): ImageSource {
  try {
    const u = new URL(src);
    if (u.protocol !== "https:" && u.protocol !== "http:") return { kind: "none" };
    return { kind: "remote", src, host: u.host };
  } catch {
    return { kind: "none" };
  }
}
