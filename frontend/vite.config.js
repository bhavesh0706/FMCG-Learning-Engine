import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Unit and component tests (npm test). Separate from vite.config.js, which requires a real backend address.
export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true, // Testing Library cleans up after each test
    include: ["src/**/*.test.{js,jsx}"],
    env: { VITE_API_BASE_URL: "http://api.test" },
  },
});
