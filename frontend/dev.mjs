import { createServer } from "vite";

const server = await createServer({ server: { host: "127.0.0.1", port: 5174, strictPort: true } });
await server.listen();
process.stdin.resume();
process.stdin.once("end", () => server.close());
