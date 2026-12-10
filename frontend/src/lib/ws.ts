export function connectLiveSocket(onMessage: (msg: any) => void): () => void {
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  const url = `${proto}://${window.location.host}/ws/live`;
  let ws: WebSocket | null = null;
  let closed = false;
  let timer: number | null = null;

  const open = () => {
    if (closed) return;
    ws = new WebSocket(url);
    ws.onmessage = (ev) => {
      try {
        onMessage(JSON.parse(ev.data));
      } catch {
        // ignore malformed frames
      }
    };
    ws.onclose = () => {
      if (!closed) {
        timer = window.setTimeout(open, 3000);
      }
    };
  };

  open();
  return () => {
    closed = true;
    if (timer !== null) window.clearTimeout(timer);
    if (ws) ws.close();
  };
}
