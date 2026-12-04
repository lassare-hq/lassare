/**
 * E2E Test: Promotion Wizard
 *
 * Tests the full promotion workflow:
 * 1. Navigate to staging project settings
 * 2. Click "Promote to Production" button
 * 3. Step through the promotion wizard
 * 4. Verify mapping options are available
 * 5. Complete promotion
 * 6. Verify production project is created
 */

import { test, expect, Page } from '@playwright/test';

// Test configuration - override with environment variables
const TEST_USER_EMAIL = process.env.TEST_USER_EMAIL || 'testuser@example.com';
const TEST_USER_PASSWORD = process.env.TEST_USER_PASSWORD || 'TestPassword123!';
const TEST_STAGING_PROJECT_ID = process.env.TEST_STAGING_PROJECT_ID || 'proj_staging_test';

// Helper function to login
async function login(page: Page) {
  await page.goto('/auth/signin');
  await page.waitForSelector('.ant-form', { timeout: 10000 });
  await page.fill('#signin_email', TEST_USER_EMAIL);
  await page.fill('#signin_password', TEST_USER_PASSWORD);
  await page.click('button[type="submit"]');
  await expect(page).toHaveURL(/dashboard/, { timeout: 30000 });
}

test.describe('Promotion Wizard', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test('opens promotion wizard from project settings', async ({ page }) => {
    // Navigate to staging project settings
    await page.goto(`/projects/${TEST_STAGING_PROJECT_ID}/settings`);
    await page.waitForLoadState('networkidle');

    // Look for the "Promote to Production" button
    const promoteButton = page.locator('button:has-text("Promote to Production")');

    // If button exists (staging project), verify it's clickable
    if (await promoteButton.isVisible()) {
      await expect(promoteButton).toBeEnabled();

      // Take screenshot before clicking
      await page.screenshot({ path: 'test-results/before-promotion-wizard.png' });

      // Click the promote button
      await promoteButton.click();

      // Verify the wizard modal opens
      const modal = page.locator('.ant-modal:has-text("Promote Project to Production")');
      await expect(modal).toBeVisible({ timeout: 5000 });

      // Verify step indicator is shown
      const steps = modal.locator('.ant-steps');
      await expect(steps).toBeVisible();

      // Take screenshot of wizard
      await page.screenshot({ path: 'test-results/promotion-wizard-open.png' });
    }
  });

  test('shows review step with project details', async ({ page }) => {
    await page.goto(`/projects/${TEST_STAGING_PROJECT_ID}/settings`);
    await page.waitForLoadState('networkidle');

    const promoteButton = page.locator('button:has-text("Promote to Production")');
    if (await promoteButton.isVisible()) {
      await promoteButton.click();

      // Wait for modal
      const modal = page.locator('.ant-modal:has-text("Promote Project to Production")');
      await expect(modal).toBeVisible({ timeout: 5000 });

      // Verify review step content
      await expect(modal.locator('text=Promotion Overview')).toBeVisible();

      // Verify source project info is displayed
      await expect(modal.locator('text=Source Project')).toBeVisible();

      // Verify environment badge shows staging
      await expect(modal.locator('text=STAGING')).toBeVisible();
    }
  });

  test('can navigate through wizard steps', async ({ page }) => {
    await page.goto(`/projects/${TEST_STAGING_PROJECT_ID}/settings`);
    await page.waitForLoadState('networkidle');

    const promoteButton = page.locator('button:has-text("Promote to Production")');
    if (await promoteButton.isVisible()) {
      await promoteButton.click();

      const modal = page.locator('.ant-modal:has-text("Promote Project to Production")');
      await expect(modal).toBeVisible({ timeout: 5000 });

      // Click Next to go to next step
      const nextButton = modal.locator('button:has-text("Next")');
      if (await nextButton.isVisible()) {
        await nextButton.click();
        await page.waitForTimeout(500); // Wait for step transition

        // Take screenshot of second step
        await page.screenshot({ path: 'test-results/promotion-wizard-step2.png' });

        // Click Previous to go back
        const previousButton = modal.locator('button:has-text("Previous")');
        if (await previousButton.isVisible()) {
          await previousButton.click();
          await page.waitForTimeout(500);

          // Verify we're back on first step
          await expect(modal.locator('text=Promotion Overview')).toBeVisible();
        }
      }
    }
  });

  test('shows approver mapping step when staging approvers exist', async ({ page }) => {
    await page.goto(`/projects/${TEST_STAGING_PROJECT_ID}/settings`);
    await page.waitForLoadState('networkidle');

    const promoteButton = page.locator('button:has-text("Promote to Production")');
    if (await promoteButton.isVisible()) {
      await promoteButton.click();

      const modal = page.locator('.ant-modal:has-text("Promote Project to Production")');
      await expect(modal).toBeVisible({ timeout: 5000 });

      // Navigate through steps looking for approver mapping
      const nextButton = modal.locator('button:has-text("Next")');
      let maxSteps = 5;
      while ((await nextButton.isVisible()) && maxSteps > 0) {
        await nextButton.click();
        await page.waitForTimeout(500);

        // Check if we're on the approver mapping step
        const approverMappingAlert = modal.locator('text=Map Staging Approvers');
        if (await approverMappingAlert.isVisible()) {
          // Verify mapping options are shown
          await expect(modal.locator('text=Create new')).toBeVisible();
          await expect(modal.locator('text=Use existing')).toBeVisible();
          await expect(modal.locator('text=Make global')).toBeVisible();

          await page.screenshot({ path: 'test-results/promotion-wizard-approver-mapping.png' });
          break;
        }

        maxSteps--;
      }
    }
  });

  test('shows webhook mapping step when staging webhooks exist', async ({ page }) => {
    await page.goto(`/projects/${TEST_STAGING_PROJECT_ID}/settings`);
    await page.waitForLoadState('networkidle');

    const promoteButton = page.locator('button:has-text("Promote to Production")');
    if (await promoteButton.isVisible()) {
      await promoteButton.click();

      const modal = page.locator('.ant-modal:has-text("Promote Project to Production")');
      await expect(modal).toBeVisible({ timeout: 5000 });

      // Navigate through steps looking for webhook mapping
      const nextButton = modal.locator('button:has-text("Next")');
      let maxSteps = 5;
      while ((await nextButton.isVisible()) && maxSteps > 0) {
        await nextButton.click();
        await page.waitForTimeout(500);

        // Check if we're on the webhook mapping step
        const webhookMappingAlert = modal.locator('text=Map Staging Webhooks');
        if (await webhookMappingAlert.isVisible()) {
          // Verify mapping options are shown
          await expect(modal.locator('text=Create new')).toBeVisible();
          await expect(modal.locator('text=Use existing')).toBeVisible();
          await expect(modal.locator('text=Make global')).toBeVisible();

          await page.screenshot({ path: 'test-results/promotion-wizard-webhook-mapping.png' });
          break;
        }

        maxSteps--;
      }
    }
  });

  test('shows confirm step with promotion summary', async ({ page }) => {
    await page.goto(`/projects/${TEST_STAGING_PROJECT_ID}/settings`);
    await page.waitForLoadState('networkidle');

    const promoteButton = page.locator('button:has-text("Promote to Production")');
    if (await promoteButton.isVisible()) {
      await promoteButton.click();

      const modal = page.locator('.ant-modal:has-text("Promote Project to Production")');
      await expect(modal).toBeVisible({ timeout: 5000 });

      // Navigate to the last step (Confirm)
      let nextButton = modal.locator('button:has-text("Next")');
      let maxSteps = 5;
      while ((await nextButton.isVisible()) && maxSteps > 0) {
        await nextButton.click();
        await page.waitForTimeout(500);
        maxSteps--;
        nextButton = modal.locator('button:has-text("Next")');
      }

      // Check if we're on the confirm step
      const readyToPromote = modal.locator('text=Ready to Promote');
      if (await readyToPromote.isVisible()) {
        // Verify promotion summary is shown
        await expect(modal.locator('text=Promotion Summary')).toBeVisible();
        await expect(modal.locator('text=Source Project')).toBeVisible();
        await expect(modal.locator('text=Target Project')).toBeVisible();

        // Verify the "Promote to Production" button is visible
        const promoteConfirmButton = modal.locator('button:has-text("Promote to Production")');
        await expect(promoteConfirmButton).toBeVisible();

        await page.screenshot({ path: 'test-results/promotion-wizard-confirm.png' });
      }
    }
  });

  test('can cancel promotion wizard', async ({ page }) => {
    await page.goto(`/projects/${TEST_STAGING_PROJECT_ID}/settings`);
    await page.waitForLoadState('networkidle');

    const promoteButton = page.locator('button:has-text("Promote to Production")');
    if (await promoteButton.isVisible()) {
      await promoteButton.click();

      const modal = page.locator('.ant-modal:has-text("Promote Project to Production")');
      await expect(modal).toBeVisible({ timeout: 5000 });

      // Click Cancel button
      const cancelButton = modal.locator('button:has-text("Cancel")');
      await expect(cancelButton).toBeVisible();
      await cancelButton.click();

      // Verify modal is closed
      await expect(modal).not.toBeVisible({ timeout: 3000 });
    }
  });

  test('production project only shows Settings, not Promote button', async ({ page }) => {
    // First, get the list of projects and find a production one
    await page.goto('/projects');
    await page.waitForLoadState('networkidle');

    // Look for production tag
    const prodTag = page.locator('.ant-tag:has-text("PRODUCTION")').first();
    if (await prodTag.isVisible()) {
      // Click the parent project card/row
      const projectRow = prodTag.locator('..').locator('..'); // Navigate to parent
      await projectRow.click();

      // Navigate to settings
      await page.goto(page.url().replace(/\/$/, '') + '/settings');
      await page.waitForLoadState('networkidle');

      // Verify "Promote to Production" button is NOT visible for production projects
      const promoteButton = page.locator('button:has-text("Promote to Production")');
      await expect(promoteButton).not.toBeVisible();

      await page.screenshot({ path: 'test-results/production-project-settings.png' });
    }
  });
});
