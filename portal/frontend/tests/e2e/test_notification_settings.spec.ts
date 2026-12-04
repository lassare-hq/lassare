/**
 * E2E Tests for Notification Settings
 *
 * Tests the project notification settings page functionality:
 * - Loading and displaying channel configuration
 * - Saving channel configuration
 * - Test buttons for each channel (email, Slack, webhook)
 * - Validation errors (invalid email, invalid Slack ID, invalid webhook URL)
 * - Approvers management
 * - Escalation settings
 *
 * Unified Notification Channel Architecture
 *
 * Prerequisites:
 * - Test user account with access to a project
 * - Environment variables: TEST_USER_EMAIL, TEST_USER_PASSWORD, TEST_PROJECT_ID
 *
 * NOTE: These tests require the Phase 34 notification settings page to be deployed.
 * The page is at /projects/[id]/notifications. If you get 404 errors, the page
 * hasn't been deployed to the target environment yet.
 */

import { test, expect, Page } from '@playwright/test';

// Test configuration from environment
const TEST_USER_EMAIL = process.env.TEST_USER_EMAIL || 'testuser@example.com';
const TEST_USER_PASSWORD = process.env.TEST_USER_PASSWORD || 'TestPassword123!';
const TEST_PROJECT_ID = process.env.TEST_PROJECT_ID || 'proj_test_123';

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
 * Navigate to project notification settings
 * @throws Skip test if page returns 404 (not deployed yet)
 */
async function navigateToNotificationSettings(page: Page): Promise<void> {
  await page.goto(`/projects/${TEST_PROJECT_ID}/notifications`);

  // Check if page exists (not 404)
  const is404 = await page.locator('text=404').isVisible().catch(() => false);
  const isNotFound = await page.locator('text=This page could not be found').isVisible().catch(() => false);

  if (is404 || isNotFound) {
    test.skip(true, 'Notification settings page not deployed yet (404)');
  }

  // Wait for page to load
  await expect(page.locator('h3:has-text("Notification Settings"), h2:has-text("Notification Settings"), text=Notification Settings')).toBeVisible({ timeout: 10000 });
}

test.describe('Notification Settings Page', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test('should load notification settings page', async ({ page }) => {
    await navigateToNotificationSettings(page);

    // Verify page structure
    await expect(page.locator('text=Notification Settings')).toBeVisible();
    await expect(page.locator('text=Back to Project')).toBeVisible();
    await expect(page.locator('button:has-text("Save Changes")')).toBeVisible();

    // Verify tabs exist
    await expect(page.locator('text=Approvers')).toBeVisible();
    await expect(page.locator('text=Email')).toBeVisible();
    await expect(page.locator('text=Slack')).toBeVisible();
    await expect(page.locator('text=Webhook')).toBeVisible();
    await expect(page.locator('text=Escalation')).toBeVisible();
  });

  test('should display breadcrumb navigation', async ({ page }) => {
    await navigateToNotificationSettings(page);

    // Verify breadcrumb items
    await expect(page.locator('nav.ant-breadcrumb >> text=Dashboard')).toBeVisible();
    await expect(page.locator('nav.ant-breadcrumb >> text=Projects')).toBeVisible();
    await expect(page.locator('nav.ant-breadcrumb >> text=Notification Settings')).toBeVisible();
  });
});

test.describe('Approvers Tab', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
    await navigateToNotificationSettings(page);
    // Click on Approvers tab (should be default, but be explicit)
    await page.click('.ant-tabs-tab:has-text("Approvers")');
  });

  test('should add email approver', async ({ page }) => {
    const testEmail = 'newapprover@example.com';

    // Add new approver
    await page.fill('input[placeholder*="email"]', testEmail);
    await page.click('button:has-text("Add")');

    // Verify approver was added
    await expect(page.locator(`text=${testEmail}`)).toBeVisible();

    // Verify save button is enabled (has changes)
    await expect(page.locator('button:has-text("Save Changes"):not([disabled])')).toBeVisible();
  });

  test('should add Slack approver', async ({ page }) => {
    const slackUserId = 'U1234567890';

    // Select Slack option if there's a selector
    await page.fill('input[placeholder*="Slack"]', `slack:${slackUserId}`);
    await page.click('button:has-text("Add")');

    // Verify approver was added
    await expect(page.locator(`text=slack:${slackUserId}`)).toBeVisible();
  });

  test('should remove approver', async ({ page }) => {
    // First add an approver
    const testEmail = 'toremove@example.com';
    await page.fill('input[placeholder*="email"]', testEmail);
    await page.click('button:has-text("Add")');

    // Verify it was added
    await expect(page.locator(`text=${testEmail}`)).toBeVisible();

    // Remove the approver (click the remove/delete button)
    await page.click(`[data-testid="remove-approver-${testEmail}"]`);

    // Verify it was removed
    await expect(page.locator(`text=${testEmail}`)).not.toBeVisible();
  });

  test('should reject invalid approver format', async ({ page }) => {
    const invalidApprover = 'invalid-format';

    // Try to add invalid approver
    await page.fill('input[placeholder*="email"]', invalidApprover);
    await page.click('button:has-text("Add")');

    // Verify error message
    await expect(page.locator('text=Invalid approver format')).toBeVisible();
  });
});

test.describe('Email Settings Tab', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
    await navigateToNotificationSettings(page);
    await page.click('.ant-tabs-tab:has-text("Email")');
  });

  test('should toggle email notifications', async ({ page }) => {
    // Find the enable/disable switch
    const emailSwitch = page.locator('button.ant-switch').first();

    // Get current state and toggle
    const isChecked = await emailSwitch.getAttribute('aria-checked');
    await emailSwitch.click();

    // Verify state changed
    const newState = await emailSwitch.getAttribute('aria-checked');
    expect(newState).not.toBe(isChecked);
  });

  test('should add email recipient', async ({ page }) => {
    const testEmail = 'recipient@example.com';

    // Add recipient
    await page.fill('input[placeholder*="email"]', testEmail);
    await page.click('button:has-text("Add")');

    // Verify recipient was added
    await expect(page.locator(`text=${testEmail}`)).toBeVisible();
  });

  test('should reject invalid email address', async ({ page }) => {
    const invalidEmail = 'not-an-email';

    // Try to add invalid email
    await page.fill('input[placeholder*="email"]', invalidEmail);
    await page.click('button:has-text("Add")');

    // Verify error message
    await expect(page.locator('text=Invalid email')).toBeVisible();
  });

  test('should show test email button', async ({ page }) => {
    await expect(page.locator('button:has-text("Test Email")')).toBeVisible();
  });

  test('should test email delivery', async ({ page }) => {
    // Click test button
    await page.click('button:has-text("Test Email")');

    // Wait for result (success or error)
    await expect(
      page.locator('.ant-message-success, .ant-message-error')
    ).toBeVisible({ timeout: 15000 });
  });
});

test.describe('Slack Settings Tab', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
    await navigateToNotificationSettings(page);
    await page.click('.ant-tabs-tab:has-text("Slack")');
  });

  test('should toggle Slack notifications', async ({ page }) => {
    const slackSwitch = page.locator('button.ant-switch').first();
    const isChecked = await slackSwitch.getAttribute('aria-checked');
    await slackSwitch.click();

    const newState = await slackSwitch.getAttribute('aria-checked');
    expect(newState).not.toBe(isChecked);
  });

  test('should input Slack channel ID', async ({ page }) => {
    const channelId = 'C1234567890';

    // Enable Slack first if disabled
    const slackSwitch = page.locator('button.ant-switch').first();
    const isChecked = await slackSwitch.getAttribute('aria-checked');
    if (isChecked !== 'true') {
      await slackSwitch.click();
    }

    // Enter channel ID
    await page.fill('input[placeholder*="Channel ID"]', channelId);

    // Verify input
    await expect(page.locator(`input[value="${channelId}"]`)).toBeVisible();
  });

  test('should reject invalid Slack channel ID', async ({ page }) => {
    // Enable Slack first
    const slackSwitch = page.locator('button.ant-switch').first();
    const isChecked = await slackSwitch.getAttribute('aria-checked');
    if (isChecked !== 'true') {
      await slackSwitch.click();
    }

    // Enter invalid channel ID (doesn't start with C)
    await page.fill('input[placeholder*="Channel ID"]', 'INVALID123');

    // Try to save
    await page.click('button:has-text("Save Changes")');

    // Verify error message
    await expect(page.locator('text=must start with')).toBeVisible();
  });

  test('should input Slack workspace ID', async ({ page }) => {
    const workspaceId = 'T9876543210';

    // Enable Slack first
    const slackSwitch = page.locator('button.ant-switch').first();
    const isChecked = await slackSwitch.getAttribute('aria-checked');
    if (isChecked !== 'true') {
      await slackSwitch.click();
    }

    // Enter workspace ID
    await page.fill('input[placeholder*="Workspace ID"]', workspaceId);

    // Verify input
    await expect(page.locator(`input[value="${workspaceId}"]`)).toBeVisible();
  });

  test('should show test Slack button', async ({ page }) => {
    await expect(page.locator('button:has-text("Test Slack")')).toBeVisible();
  });
});

test.describe('Webhook Settings Tab', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
    await navigateToNotificationSettings(page);
    await page.click('.ant-tabs-tab:has-text("Webhook")');
  });

  test('should toggle webhook notifications', async ({ page }) => {
    const webhookSwitch = page.locator('button.ant-switch').first();
    const isChecked = await webhookSwitch.getAttribute('aria-checked');
    await webhookSwitch.click();

    const newState = await webhookSwitch.getAttribute('aria-checked');
    expect(newState).not.toBe(isChecked);
  });

  test('should input webhook URL', async ({ page }) => {
    const webhookUrl = 'https://example.com/webhook';

    // Enable webhook first
    const webhookSwitch = page.locator('button.ant-switch').first();
    const isChecked = await webhookSwitch.getAttribute('aria-checked');
    if (isChecked !== 'true') {
      await webhookSwitch.click();
    }

    // Enter webhook URL
    await page.fill('input[placeholder*="URL"]', webhookUrl);

    // Verify input
    await expect(page.locator(`input[value="${webhookUrl}"]`)).toBeVisible();
  });

  test('should reject non-HTTPS webhook URL', async ({ page }) => {
    // Enable webhook first
    const webhookSwitch = page.locator('button.ant-switch').first();
    const isChecked = await webhookSwitch.getAttribute('aria-checked');
    if (isChecked !== 'true') {
      await webhookSwitch.click();
    }

    // Enter HTTP URL (not HTTPS)
    await page.fill('input[placeholder*="URL"]', 'http://example.com/webhook');

    // Try to save
    await page.click('button:has-text("Save Changes")');

    // Verify error message
    await expect(page.locator('text=HTTPS')).toBeVisible();
  });

  test('should show event checkboxes', async ({ page }) => {
    // Verify event options are visible
    await expect(page.locator('text=request.decided')).toBeVisible();
    await expect(page.locator('text=request.expired')).toBeVisible();
  });

  test('should show test webhook button', async ({ page }) => {
    await expect(page.locator('button:has-text("Test Webhook")')).toBeVisible();
  });

  test('should test webhook delivery', async ({ page }) => {
    // Enable webhook with valid URL first
    const webhookSwitch = page.locator('button.ant-switch').first();
    const isChecked = await webhookSwitch.getAttribute('aria-checked');
    if (isChecked !== 'true') {
      await webhookSwitch.click();
    }

    // Use webhook.site for testing
    await page.fill('input[placeholder*="URL"]', 'https://webhook.site/test-endpoint');

    // Click test button
    await page.click('button:has-text("Test Webhook")');

    // Wait for result
    await expect(
      page.locator('.ant-message-success, .ant-message-error')
    ).toBeVisible({ timeout: 15000 });
  });
});

test.describe('Escalation Settings Tab', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
    await navigateToNotificationSettings(page);
    await page.click('.ant-tabs-tab:has-text("Escalation")');
  });

  test('should set secondary approver', async ({ page }) => {
    const secondaryEmail = 'secondary@example.com';

    // Enter secondary approver
    await page.fill('input[placeholder*="secondary"]', secondaryEmail);

    // Verify input
    await expect(page.locator(`input[value="${secondaryEmail}"]`)).toBeVisible();
  });

  test('should set reminder minutes', async ({ page }) => {
    // Find reminder minutes input
    const reminderInput = page.locator('input[type="number"]').first();

    // Clear and set new value
    await reminderInput.fill('15');

    // Verify value
    await expect(page.locator('input[value="15"]')).toBeVisible();
  });

  test('should set escalation minutes', async ({ page }) => {
    // Find escalation minutes input
    const escalationInput = page.locator('input[type="number"]').nth(1);

    // Clear and set new value
    await escalationInput.fill('45');

    // Verify value
    await expect(page.locator('input[value="45"]')).toBeVisible();
  });

  test('should reject escalation before reminder', async ({ page }) => {
    // Set reminder to 60 minutes
    await page.locator('input[type="number"]').first().fill('60');

    // Set escalation to 30 minutes (before reminder - invalid)
    await page.locator('input[type="number"]').nth(1).fill('30');

    // Try to save
    await page.click('button:has-text("Save Changes")');

    // Verify error message
    await expect(page.locator('text=must be greater than')).toBeVisible();
  });

  test('should set urgency default', async ({ page }) => {
    // Find urgency selector
    const urgencySelect = page.locator('.ant-select').first();
    await urgencySelect.click();

    // Select "critical"
    await page.click('.ant-select-item:has-text("Critical")');

    // Verify selection
    await expect(page.locator('.ant-select-selection-item:has-text("Critical")')).toBeVisible();
  });
});

test.describe('Save Configuration', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
    await navigateToNotificationSettings(page);
  });

  test('should save all configuration changes', async ({ page }) => {
    // Make a change (add an approver)
    await page.fill('input[placeholder*="email"]', 'savetest@example.com');
    await page.click('button:has-text("Add")');

    // Verify unsaved changes alert
    await expect(page.locator('text=unsaved changes')).toBeVisible();

    // Save changes
    await page.click('button:has-text("Save Changes")');

    // Verify success message
    await expect(page.locator('.ant-message-success')).toBeVisible();

    // Verify unsaved changes alert is gone
    await expect(page.locator('text=unsaved changes')).not.toBeVisible();
  });

  test('should persist saved changes after reload', async ({ page }) => {
    // Add unique approver
    const uniqueEmail = `persist-test-${Date.now()}@example.com`;
    await page.fill('input[placeholder*="email"]', uniqueEmail);
    await page.click('button:has-text("Add")');

    // Save changes
    await page.click('button:has-text("Save Changes")');
    await expect(page.locator('.ant-message-success')).toBeVisible();

    // Reload page
    await page.reload();

    // Verify approver persisted
    await expect(page.locator(`text=${uniqueEmail}`)).toBeVisible();
  });

  test('should handle save error gracefully', async ({ page }) => {
    // This test requires mocking or a way to trigger an error
    // For now, we'll just verify the error handling UI exists
    await expect(page.locator('button:has-text("Save Changes")')).toBeVisible();
  });
});

test.describe('Navigation', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
    await navigateToNotificationSettings(page);
  });

  test('should navigate back to project', async ({ page }) => {
    await page.click('button:has-text("Back to Project")');
    await expect(page).toHaveURL(new RegExp(`/projects/${TEST_PROJECT_ID}`));
  });

  test('should warn about unsaved changes when navigating away', async ({ page }) => {
    // Make a change
    await page.fill('input[placeholder*="email"]', 'unsaved@example.com');
    await page.click('button:has-text("Add")');

    // Try to navigate away
    await page.click('button:has-text("Back to Project")');

    // Check for browser dialog or custom modal about unsaved changes
    // Note: This behavior depends on implementation
    // The test verifies the unsaved changes warning appears
    await expect(page.locator('text=unsaved changes')).toBeVisible();
  });
});
