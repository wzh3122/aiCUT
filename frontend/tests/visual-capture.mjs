import { chromium } from "@playwright/test";
import path from "node:path";

const edge = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
const baseURL = process.env.VISUAL_BASE_URL || "http://127.0.0.1:5173";
const taskId = process.env.VISUAL_TASK_ID;
const outputDir = path.resolve("..", "docs", "screenshots");
const browser = await chromium.launch({ executablePath: edge, headless: true });

const routes = [
  ["dashboard", "/dashboard"],
  ["tasks", "/tasks"],
  ["new-task", "/tasks/new"],
  ["assets", "/assets"],
  ...(taskId ? [["editor", `/tasks/${taskId}/editor`]] : []),
];

const findings = [];
for (const [name, route] of routes) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
  page.on("pageerror", error => errors.push(error.message));
  await page.goto(`${baseURL}${route}`, { waitUntil: "networkidle" });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  await page.screenshot({ path: path.join(outputDir, `${name}.png`), fullPage: true });
  findings.push({ name, route, overflow, errors });
  await page.close();
}

const mobile = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
await mobile.goto(`${baseURL}/dashboard`, { waitUntil: "networkidle" });
const mobileOverflow = await mobile.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
await mobile.screenshot({ path: path.join(outputDir, "dashboard-mobile.png"), fullPage: true });
findings.push({ name: "dashboard-mobile", route: "/dashboard", overflow: mobileOverflow, errors: [] });
await mobile.close();

await browser.close();
console.log(JSON.stringify(findings, null, 2));
