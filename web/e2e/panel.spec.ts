import { expect, test, type Page } from "@playwright/test";

// Gercek filo backend'i (e2e/fixtures/fleet.yaml) uzerinde operator akislari.

async function login(page: Page, user = "ops", pass = "e2e-ops-pass") {
  await page.goto("/");
  await page.getByLabel("Kullanıcı adı").fill(user);
  await page.getByLabel("Parola").fill(pass);
  await page.getByRole("button", { name: "Giriş yap" }).click();
}

function trackErrors(page: Page) {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  return errors;
}

test("hatali parola reddedilir", async ({ page }) => {
  await login(page, "ops", "yanlis-parola");
  await expect(page.getByRole("alert")).toContainText("Kullanıcı adı ya da parola hatalı.");
});

test("giris, tum ekranlarda gezinme ve cikis", async ({ page }) => {
  const errors = trackErrors(page);
  await login(page);
  await expect(page).toHaveURL(/#\/overview$/);
  await expect(page.getByRole("img", { name: "Filo haritası" })).toContainText("Robot 1");
  await expect(page.getByRole("status").filter({ hasText: "Canlı" })).toBeVisible();

  const nav = page.getByRole("navigation");
  for (const [label, path] of [
    ["Siparişler", "orders"],
    ["Alarmlar", "alarms"],
    ["Robotlar", "robots"],
    ["Envanter", "inventory"],
    ["Analitik", "analytics"],
    ["Öngörüler", "insights"],
    ["Bakım", "maintenance"],
    ["Genel bakış", "overview"],
  ] as const) {
    await nav.getByRole("link", { name: label }).click();
    await expect(page).toHaveURL(new RegExp(`#/${path}$`));
    await expect(nav.getByRole("link", { name: label })).toHaveAttribute("aria-current", "page");
  }

  // Oturum yenilemeden sonra korunur
  await page.reload();
  await expect(nav.getByRole("link", { name: "Genel bakış" })).toBeVisible();

  await page.getByRole("button", { name: /ops/ }).click();
  await page.getByRole("menuitem", { name: "Çıkış yap" }).click();
  await expect(page.getByRole("button", { name: "Giriş yap" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("operator siparis olusturur ve detayini gorur", async ({ page }) => {
  const errors = trackErrors(page);
  await login(page);
  await page.getByRole("navigation").getByRole("link", { name: "Siparişler" }).click();
  await page.getByRole("button", { name: "Yeni sipariş" }).click();

  const form = page.getByRole("form", { name: "Yeni taşıma siparişi" });
  const pick = form.getByLabel("Alınacak palet");
  const drop = form.getByLabel("Bırakılacak yer");
  await pick.selectOption({ label: "IN_1 · dolu" });
  await drop.selectOption({ label: "ST_3 · boş" });
  await form.getByRole("button", { name: "Siparişi oluştur" }).click();

  await expect(page.getByText(/oluşturuldu$/)).toBeVisible();
  await expect(page).toHaveURL(/#\/orders\/[^/]+$/);
  expect(errors).toEqual([]);
});

test("entegrasyon ekrani sadece admin icin", async ({ page }) => {
  await login(page);
  await expect(page.getByRole("navigation").getByRole("link", { name: "Siparişler" })).toBeVisible();
  await expect(page.getByRole("navigation").getByRole("link", { name: "Entegrasyon" })).toHaveCount(0);
  await page.getByRole("button", { name: /ops/ }).click();
  await page.getByRole("menuitem", { name: "Çıkış yap" }).click();

  await login(page, "admin", "e2e-admin-pass");
  await page.getByRole("navigation").getByRole("link", { name: "Entegrasyon" }).click();
  await expect(page).toHaveURL(/#\/integration$/);
  await expect(page.getByRole("heading", { level: 1, name: "Entegrasyon" })).toBeVisible();
});
