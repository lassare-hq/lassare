#!/usr/bin/env npx ts-node
/**
 * Customer integration test — tests the Lassare JavaScript SDK end-to-end.
 *
 * Simulates what a real customer would do:
 *   1. Connect to the Gateway via WebSocket
 *   2. Create an approval request via pauseForHuman (blocks until decision)
 *   3. Print the result
 *
 * Prerequisites:
 *   - npm install @lassare/sdk
 *   - A Lassare API key (get from portal.lassare.com/settings/api-keys)
 *   - A project with at least one policy configured in the Portal
 *   - Approvers configured (Slack and/or email)
 *
 * Usage:
 *     export LASSARE_API_KEY="lsk_prod_xxx..."
 *     export LASSARE_PROJECT_ID="proj_xxx"
 *     export LASSARE_POLICY_ID="pol_xxx"          # optional (uses default policy)
 *     npx ts-node test-customer-flow.ts
 */

import {
  LassareClient,
  RequestStatus,
  Urgency,
  DecisionTimeoutError,
  AuthenticationError,
  ConnectionError,
  WebSocketError,
} from '../src';

async function main() {
  const apiKey = process.env.LASSARE_API_KEY;
  const projectId = process.env.LASSARE_PROJECT_ID;
  const policyId = process.env.LASSARE_POLICY_ID;

  if (!apiKey) {
    console.error('ERROR: LASSARE_API_KEY is required');
    console.error("  export LASSARE_API_KEY='lsk_prod_xxx...'");
    process.exit(1);
  }

  if (!projectId) {
    console.error('ERROR: LASSARE_PROJECT_ID is required');
    console.error("  export LASSARE_PROJECT_ID='proj_xxx'");
    console.error('  (Create a project in the Portal first)');
    process.exit(1);
  }

  console.log('='.repeat(60));
  console.log('Lassare SDK — Customer Integration Test (JavaScript)');
  console.log('='.repeat(60));
  console.log(`  Project:   ${projectId}`);
  console.log(`  Policy:    ${policyId || '(default)'}`);
  console.log();

  const client = new LassareClient({ apiKey });

  try {
    // ---- Step 1: Connect ----
    console.log('[1/3] Connecting to Gateway...');
    await client.connect();
    console.log('  Connected!\n');

    // ---- Step 2: Create approval request (blocking) ----
    console.log('[2/3] Sending approval request via pauseForHuman()');
    console.log('  Check your notifications and approve or reject...\n');

    const start = Date.now();
    const decision = await client.pauseForHuman(
      {
        projectId,
        policyId,
        payload: {
          test: true,
          source: 'test-customer-flow.ts',
          amount: 15000,
          currency: 'USD',
          description: 'Integration test payment',
        },
        title: 'SDK Test (JS): Approve $15,000 payment',
        description:
          'This is an automated test of the Lassare JavaScript SDK. Please approve or reject.',
        urgency: Urgency.STANDARD,
      },
      300000 // 5-minute timeout
    );
    const elapsed = ((Date.now() - start) / 1000).toFixed(1);

    // ---- Step 3: Print result ----
    console.log(`[3/3] Got decision in ${elapsed}s:`);
    console.log(`  Status:      ${decision.status}`);
    console.log(`  Decided by:  ${decision.decidedBy}`);
    console.log(`  Request ID:  ${decision.requestId}`);
    if (decision.comment) {
      console.log(`  Comment:     ${decision.comment}`);
    }
    console.log();

    if (decision.status === RequestStatus.APPROVED) {
      console.log('  -> In production, your agent would proceed with the action.');
    } else if (decision.status === RequestStatus.REJECTED) {
      console.log('  -> In production, your agent would abort or take an alternative path.');
    } else {
      console.log('  -> Request expired without a decision.');
    }

    console.log();
    console.log('='.repeat(60));
    console.log('Test passed!');
    console.log('='.repeat(60));
  } catch (error) {
    if (error instanceof AuthenticationError) {
      console.error('\nERROR: Authentication failed — check your API key');
    } else if (error instanceof ConnectionError) {
      console.error(`\nERROR: Connection failed — ${error.message}`);
    } else if (error instanceof DecisionTimeoutError) {
      console.error('\nTIMEOUT: No response in time');
      console.error('  Make sure you respond to the notification!');
    } else if (error instanceof WebSocketError) {
      console.error(`\nERROR: ${error.message}`);
    } else {
      console.error(`\nUNEXPECTED ERROR: ${error}`);
    }
    process.exit(1);
  } finally {
    await client.disconnect();
    console.log('\nDisconnected.');
  }
}

main();
