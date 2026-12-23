import { expect, test } from "@playwright/test";

test("login, workspace select, upload, cited chat, abstention, and cross-tenant isolation", async ({
  page,
}) => {
  await page.goto("/");

  // 1. Login as Tenant A Admin
  await page.getByLabel("Email").fill("admin-a@example.test");
  await page.getByLabel("Password").fill("DemoPass123!");
  await page.getByRole("button", { name: "Sign in" }).click();

  await page.getByRole("button", { name: /Acme Synthetic Corp/i }).click();
  await expect(page.getByRole("heading", { name: /Ask Acme Synthetic Corp/i })).toBeVisible();

  // Verify browser refresh keeps the authenticated workspace session via HttpOnly cookie
  await page.reload();
  await expect(page.getByRole("heading", { name: /Ask Acme Synthetic Corp/i })).toBeVisible();

  // 2. Upload a synthetic policy document
  await page.getByRole("tab", { name: "Documents" }).click();
  await page.getByLabel("Title (optional)").fill("Browser E2E Policy");
  await page.getByLabel(/File/i).setInputFiles({
    name: "e2e_policy.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("# E2E Policy\n\nThe emergency override code is BROWSER-SAFE-901.\n"),
  });
  await page.getByRole("button", { name: /Upload & Queue Ingestion/i }).click();

  await expect(page.getByText(/Ingestion Job: succeeded/i)).toBeVisible({ timeout: 25_000 });

  // 3. Query & inspect citation preview modal
  await page.getByRole("tab", { name: /Chat & Citations/i }).click();
  await page.getByLabel("Question").fill("What is the emergency override code BROWSER-SAFE-901?");
  await page.getByRole("button", { name: "Ask Question" }).click();

  const citeBtn = page.getByRole("button", { name: /\[c1\] Browser E2E Policy/i });
  await expect(citeBtn).toBeVisible({ timeout: 15_000 });
  await citeBtn.click();
  await expect(page.getByRole("dialog")).toContainText("BROWSER-SAFE-901");
  await page.getByRole("button", { name: "Close" }).click();

  // 4. Unanswerable question triggers abstention
  await page.getByLabel("Question").fill("What is the Martian rover battery voltage?");
  await page.getByRole("button", { name: "Ask Question" }).click();
  await expect(page.getByRole("status")).toContainText(
    /Abstained \((NO_AUTHORIZED_EVIDENCE|LOW_RETRIEVAL_CONFIDENCE)\)/,
  );

  // 5. Sign out and verify Tenant B viewer cannot retrieve Tenant A's document
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByLabel("Email").fill("viewer-b@example.test");
  await page.getByLabel("Password").fill("DemoPass123!");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("button", { name: /Beacon Synthetic Labs/i }).click();

  await page.getByLabel("Question").fill("What is the emergency override code BROWSER-SAFE-901?");
  await page.getByRole("button", { name: "Ask Question" }).click();
  await expect(page.getByRole("status")).toContainText(
    /Abstained \((NO_AUTHORIZED_EVIDENCE|LOW_RETRIEVAL_CONFIDENCE)\)/,
  );
});
