import { test, expect } from '@playwright/test';

const TEST_USER_EMAIL = process.env.TEST_USER_EMAIL || 'testuser@example.com';
const TEST_USER_PASSWORD = process.env.TEST_USER_PASSWORD || 'TestPassword123!';
const TEST_PROJECT_ID = process.env.TEST_PROJECT_ID || 'proj_test_123';

test('login and navigate to dashboard', async ({ page }) => {
  // Go to signin
  await page.goto('/auth/signin');
  
  // Wait for form
  await page.waitForSelector('.ant-form', { timeout: 10000 });
  
  // Fill in credentials
  await page.fill('#signin_email', TEST_USER_EMAIL);
  await page.fill('#signin_password', TEST_USER_PASSWORD);
  await page.click('button[type="submit"]');
  
  // Wait for redirect to dashboard
  await expect(page).toHaveURL(/dashboard/, { timeout: 30000 });
  
  // Check dashboard is loaded
  await expect(page.locator('text=Dashboard')).toBeVisible({ timeout: 10000 });
});

test('navigate to project', async ({ page }) => {
  // Login first
  await page.goto('/auth/signin');
  await page.waitForSelector('.ant-form', { timeout: 10000 });
  await page.fill('#signin_email', TEST_USER_EMAIL);
  await page.fill('#signin_password', TEST_USER_PASSWORD);
  await page.click('button[type="submit"]');
  await expect(page).toHaveURL(/dashboard/, { timeout: 30000 });
  
  // Now navigate to project page
  await page.goto(`/projects/${TEST_PROJECT_ID}`);
  
  // Take a screenshot to see where we are
  await page.screenshot({ path: 'test-results/project-page.png' });
  
  // Wait to see what's there
  await page.waitForTimeout(2000);
});

test('navigate to project notifications', async ({ page }) => {
  // Login first
  await page.goto('/auth/signin');
  await page.waitForSelector('.ant-form', { timeout: 10000 });
  await page.fill('#signin_email', TEST_USER_EMAIL);
  await page.fill('#signin_password', TEST_USER_PASSWORD);
  await page.click('button[type="submit"]');
  await expect(page).toHaveURL(/dashboard/, { timeout: 30000 });
  
  // Now navigate to project notifications page
  await page.goto(`/projects/${TEST_PROJECT_ID}/notifications`);
  
  // Take a screenshot to see where we are
  await page.screenshot({ path: 'test-results/notifications-page.png' });
  
  // Wait to see what's there
  await page.waitForTimeout(2000);
});
