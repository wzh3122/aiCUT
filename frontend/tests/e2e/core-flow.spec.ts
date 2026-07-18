import { expect, test } from "@playwright/test";

test("text workflow, reorder, replacement and refresh persistence", async ({ page }) => {
  await page.goto("/dashboard");
  const text = `端到端测试任务 ${Date.now()}。人工智能帮助团队分析数据。创作者保留最终素材选择权。`;
  await page.locator(".composer textarea").fill(text);
  await page.getByRole("button", { name: /开始智能匹配/ }).click();

  await expect(page.getByRole("button", { name: /进入编辑器/ })).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: /进入编辑器/ }).click();
  await expect(page).toHaveURL(/\/tasks\/task_.+\/editor/);
  await expect(page.locator(".done")).toContainText("分析完成");
  await expect(page.locator("article.segment-item")).toHaveCount(3);
  await expect(page.locator(".match-panel article.asset-card")).toHaveCount(3);

  await page.getByRole("button", { name: "返回任务详情" }).click();
  await expect(page).toHaveURL(/\/tasks\/task_[^/]+$/);
  await page.getByRole("button", { name: /进入编辑器/ }).click();

  const originalFirst = await page.locator("article.segment-item p").first().innerText();
  await page.getByRole("button", { name: "下移片段" }).click();
  await expect(page.locator(".toast")).toContainText("顺序已保存");
  await expect(page.locator("article.segment-item p").first()).not.toHaveText(originalFirst);

  await page.getByRole("button", { name: "素材库", exact: true }).click();
  await page.locator(".search-row input").fill("数据");
  await page.locator(".search-row button").click();
  await expect(page.locator(".asset-grid button")).not.toHaveCount(0);
  await page.locator(".asset-grid button").first().click();
  await expect(page.locator(".toast")).toContainText("最终素材已保存");

  await page.reload();
  await expect(page.locator("article.segment-item")).toHaveCount(3);
  await page.getByRole("button", { name: "已使用" }).click();
  await expect(page.locator(".used-list")).toContainText("已确认");
});

test("asset library accepts validated image upload", async ({ page }) => {
  await page.goto("/assets");
  const assetName = `端到端素材-${Date.now()}`;
  await page.getByRole("button", { name: "上传素材" }).click();
  const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=", "base64");
  await page.locator(".upload-form input[type=file]").setInputFiles({ name: "e2e.png", mimeType: "image/png", buffer: png });
  await page.locator(".upload-form input[placeholder='素材名称']").fill(assetName);
  await page.locator(".upload-form input[placeholder*='关键词']").fill("测试,数据");
  await page.getByRole("button", { name: "上传素材" }).last().click();
  await expect(page.locator(".toast")).toContainText("素材上传成功");
  await expect(page.locator(".library-grid")).toContainText(assetName);
  const card = page.locator(".library-grid article").filter({ hasText: assetName });
  await expect(card.locator("img")).toBeVisible();
  page.once("dialog", dialog => dialog.accept());
  await card.getByRole("button", { name: `删除 ${assetName}` }).click();
  await expect(page.locator(".toast")).toContainText("素材已删除");
  await expect(page.locator(".library-grid")).not.toContainText(assetName);
});
