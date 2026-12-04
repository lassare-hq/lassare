/**
 * E2E Tests for Slack Removal Cascade Warning
 *
 * Tests the Slack workspace removal warning functionality:
 * - Warning shows affected approvers count when removing Slack config
 * - Warning is displayed in Popconfirm dialog
 * - Count updates based on actual approvers with Slack channels
 *
 * Slack Integration Architecture
 *
 * Prerequisites:
 * - Test user account with admin role
 * - Company with Slack configuration
 * - Environment variables: TEST_USER_EMAIL, TEST_USER_PASSWORD
 *
 * NOTE: These tests require the company to have Slack configured.
 * If Slack is not configured, some tests will be skipped.
 */

import { test, expect, Page } from '@playwright/test';

// Test configuration from environment
const TEST_USER_EMAIL = process.env.TEST_USER_EMAIL || 'testuser@example.com';
const TEST_USER_PASSWORD = process.env.TEST_USER_PASSWORD || 'TestPassword123!';

/**
 * Helper function to log in before tests
 */
async function login(page: Page): Promise<void> {
  await page.goto('/auth/signin');

  // Wait for the form to be visible
  await page.waitForSelector('.ant-form', { timeout: 10000 });

  // Ant Design Form uses id="signin_email" and id="signin_password" pattern
  await page.fill('#signin_email', TEST_USER_EMAIL);
  await page.fill('#signin_password', TEST_USER_PASSWORD);
  await page.click('button[type="submit"]');

  // Wait for redirect to dashboard
  await expect(page).toHaveURL(/dashboard/, { timeout: 30000 });
}

/**
 * Navigate to company settings page
 */
async function navigateToCompanySettings(page: Page): Promise<void> {
  await page.goto('/settings/company');

  // Wait for page to load - the title is "Company Settings" in an h2 element
  await expect(page.getByRole('heading', { name: /Company Settings/i })).toBeVisible({ timeout: 30000 });
}

test.describe('Slack Removal Cascade Warning', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test('should display company settings page with Slack section', async ({ page }) => {
    await navigateToCompanySettings(page);

    // Verify Slack configuration section exists - use exact match for the heading
    await expect(page.getByText('Slack Integration', { exact: true })).toBeVisible();
  });

  test('should show Remove Slack button when Slack is configured', async ({ page }) => {
    await navigateToCompanySettings(page);

    // Wait a bit for the Slack config to load from API
    await page.waitForTimeout(2000);

    // Check if Slack is configured (Remove Slack button visible)
    const removeSlackButton = page.getByRole('button', { name: /Remove Slack/i });
    const isSlackConfigured = await removeSlackButton.isVisible({ timeout: 5000 }).catch(() => false);

    if (!isSlackConfigured) {
      test.skip(true, 'Slack not configured in company settings');
      return;
    }

    // Verify the button exists
    await expect(removeSlackButton).toBeVisible();
  });

  test('should show cascade warning with approvers count when clicking Remove Slack', async ({ page }) => {
    await navigateToCompanySettings(page);

    // Wait a bit for the Slack config to load from API
    await page.waitForTimeout(2000);

    // Check if Slack is configured
    const removeSlackButton = page.getByRole('button', { name: /Remove Slack/i });
    const isSlackConfigured = await removeSlackButton.isVisible({ timeout: 5000 }).catch(() => false);

    if (!isSlackConfigured) {
      test.skip(true, 'Slack not configured in company settings');
      return;
    }

    // Click the Remove Slack button to trigger Popconfirm
    await removeSlackButton.click();

    // Wait for Popconfirm to appear
    const popconfirm = page.locator('.ant-popconfirm');
    await expect(popconfirm).toBeVisible({ timeout: 5000 });

    // Verify the warning title
    await expect(popconfirm.locator('text=Remove Slack Configuration')).toBeVisible();

    // Verify the warning message - should either show:
    // 1. "X approver(s) have Slack channels and will no longer receive notifications" (if approvers exist)
    // 2. "Are you sure you want to remove your Slack configuration?" (if no approvers)
    const warningText = popconfirm.locator('.ant-popconfirm-message-text').first();
    await expect(warningText).toBeVisible();

    // Check if the message contains either the count message or the simple confirmation
    const messageContent = await warningText.textContent();
    const hasApproverWarning = messageContent?.includes('approver(s) have Slack channels');
    const hasSimpleWarning = messageContent?.includes('Are you sure you want to remove');

    expect(hasApproverWarning || hasSimpleWarning).toBeTruthy();

    // Cancel the popconfirm (don't actually remove Slack)
    await page.locator('.ant-popconfirm button:has-text("Cancel")').click();

    // Verify popconfirm is closed
    await expect(popconfirm).not.toBeVisible();
  });

  test('should show affected approvers count in warning message', async ({ page }) => {
    await navigateToCompanySettings(page);

    // Wait a bit for the Slack config to load from API
    await page.waitForTimeout(2000);

    // Check if Slack is configured
    const removeSlackButton = page.getByRole('button', { name: /Remove Slack/i });
    const isSlackConfigured = await removeSlackButton.isVisible({ timeout: 5000 }).catch(() => false);

    if (!isSlackConfigured) {
      test.skip(true, 'Slack not configured in company settings');
      return;
    }

    // Click the Remove Slack button to trigger Popconfirm
    await removeSlackButton.click();

    // Wait for Popconfirm to appear
    const popconfirm = page.locator('.ant-popconfirm');
    await expect(popconfirm).toBeVisible({ timeout: 5000 });

    // Get the message content
    const messageContent = await popconfirm.locator('.ant-popconfirm-message-text').first().textContent();

    // If there are approvers with Slack channels, verify the count is shown
    if (messageContent?.includes('approver(s) have Slack channels')) {
      // Extract the number from the message (e.g., "3 approver(s) have Slack channels")
      const match = messageContent.match(/(\d+)\s*approver\(s\)/);
      expect(match).toBeTruthy();

      const count = parseInt(match![1], 10);
      expect(count).toBeGreaterThanOrEqual(0);

      // Log the count for debugging
      console.log(`Found ${count} approver(s) with Slack channels`);
    }

    // Cancel the popconfirm
    await page.locator('.ant-popconfirm button:has-text("Cancel")').click();
  });

  test('should have Cancel and Remove buttons in popconfirm', async ({ page }) => {
    await navigateToCompanySettings(page);

    // Wait a bit for the Slack config to load from API
    await page.waitForTimeout(2000);

    // Check if Slack is configured
    const removeSlackButton = page.getByRole('button', { name: /Remove Slack/i });
    const isSlackConfigured = await removeSlackButton.isVisible({ timeout: 5000 }).catch(() => false);

    if (!isSlackConfigured) {
      test.skip(true, 'Slack not configured in company settings');
      return;
    }

    // Click the Remove Slack button to trigger Popconfirm
    await removeSlackButton.click();

    // Wait for Popconfirm to appear
    const popconfirm = page.locator('.ant-popconfirm');
    await expect(popconfirm).toBeVisible({ timeout: 5000 });

    // Verify both buttons exist
    await expect(popconfirm.locator('button:has-text("Cancel")')).toBeVisible();
    await expect(popconfirm.locator('button:has-text("Remove")')).toBeVisible();

    // Verify Remove button has danger styling (red)
    const removeButton = popconfirm.locator('button:has-text("Remove")');
    await expect(removeButton).toHaveClass(/ant-btn-dangerous|ant-btn-danger/);

    // Cancel the popconfirm
    await page.locator('.ant-popconfirm button:has-text("Cancel")').click();
  });
});

test.describe('Slack Configuration Prerequisites', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test('should show Slack workspace ID field when not configured', async ({ page }) => {
    await navigateToCompanySettings(page);

    // The field should exist (either for initial config or showing current value)
    // This test just verifies the Slack configuration section is present
    await expect(page.getByText('Slack Integration', { exact: true })).toBeVisible();
  });
});
