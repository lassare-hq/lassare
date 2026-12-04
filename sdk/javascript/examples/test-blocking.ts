#!/usr/bin/env npx ts-node
/**
 * Test script to demonstrate Lassare SDK blocking behavior.
 *
 * This script shows how pauseForHuman() BLOCKS execution until a human
 * approves, rejects, or the request expires. Run this to experience the
 * actual blocking behavior in your terminal.
 *
 * Usage:
 *     # Set environment variables
 *     export LASSARE_API_KEY="lsk_your_api_key_here"
 *     export LASSARE_PROJECT_ID="proj_your_project_id"
 *     export LASSARE_POLICY_ID="pol_your_policy_id"  # optional
 *     export LASSARE_WS_URL="wss://ws-dev.lassare.com"  # optional, defaults to wss://ws.lassare.com
 *
 *     # Run the script (requires ts-node)
 *     npx ts-node test-blocking.ts
 *
 * What happens:
 *     1. Script creates an approval request
 *     2. Notifications are sent to your configured approvers
 *     3. Script BLOCKS here - waiting for approval
 *     4. Once approved/rejected/expired, script continues and prints the result
 *
 * This is exactly what your AI agent will experience when calling pauseForHuman().
 */

import { LassareClient, RequestStatus, DecisionTimeoutError } from '../src';

async function main() {
  // Get configuration from environment
  const apiKey = process.env.LASSARE_API_KEY;
  const projectId = process.env.LASSARE_PROJECT_ID;
  const policyId = process.env.LASSARE_POLICY_ID; // Optional
  const wsUrl = process.env.LASSARE_WS_URL || 'wss://ws.lassare.com';

  if (!apiKey) {
    console.error('Error: LASSARE_API_KEY environment variable is required');
    console.error("Set it with: export LASSARE_API_KEY='lsk_your_key_here'");
    process.exit(1);
  }

  if (!projectId) {
    console.error('Error: LASSARE_PROJECT_ID environment variable is required');
    console.error("Set it with: export LASSARE_PROJECT_ID='proj_your_id_here'");
    process.exit(1);
  }

  console.log('='.repeat(60));
  console.log('Lassare SDK Blocking Test');
  console.log('='.repeat(60));
  console.log();
  console.log(`WS URL:     ${wsUrl}`);
  console.log(`Project ID: ${projectId}`);
  console.log(`Policy ID:  ${policyId || '(default)'}`);
  console.log();

  // Initialize client and connect
  const client = new LassareClient({
    apiKey,
    wsUrl,
  });
  await client.connect();

  // Create request
  const request = {
    projectId,
    policyId,
    title: 'Test Blocking Behavior',
    description: 'This is a test to verify the SDK blocking behavior works correctly.',
    payload: {
      test: true,
      source: 'test-blocking.ts',
      timestamp: new Date().toISOString(),
    },
  };

  console.log('Creating approval request...');
  console.log();
  console.log('-'.repeat(60));
  console.log('>>> pauseForHuman() called - BLOCKING until decision...');
  console.log('-'.repeat(60));
  console.log();
  console.log('Go to your email/Slack and approve or reject this request.');
  console.log('This script will wait here until you do.');
  console.log();

  const startTime = Date.now();

  try {
    // This call BLOCKS until decision
    const decision = await client.pauseForHuman(request);

    const elapsed = (Date.now() - startTime) / 1000;

    console.log('-'.repeat(60));
    console.log(`>>> pauseForHuman() returned after ${elapsed.toFixed(1)} seconds`);
    console.log('-'.repeat(60));
    console.log();

    if (decision.status === RequestStatus.APPROVED) {
      console.log(`APPROVED by ${decision.decidedBy}`);
      if (decision.comment) {
        console.log(`Comment: ${decision.comment}`);
      }
      console.log();
      console.log('In your agent code, execution would continue here.');
    } else if (decision.status === RequestStatus.REJECTED) {
      console.log(`REJECTED by ${decision.decidedBy}`);
      if (decision.comment) {
        console.log(`Reason: ${decision.comment}`);
      }
      console.log();
      console.log('In your agent code, you would handle this rejection.');
    } else {
      // EXPIRED
      console.log('REQUEST EXPIRED');
      console.log('No decision was made before the request expired.');
      console.log();
      console.log('In your agent code, you would handle this timeout.');
    }
  } catch (error) {
    if (error instanceof DecisionTimeoutError) {
      console.log('-'.repeat(60));
      console.log(`>>> SDK TIMEOUT after ${error.timeoutMs}ms`);
      console.log('-'.repeat(60));
      console.log();
      console.log('The SDK timeout was reached before a decision was made.');
      console.log(`Request ID: ${error.requestId}`);
      console.log('The request may still be pending on the Gateway.');
    } else {
      console.error(`ERROR: ${error}`);
      process.exit(1);
    }
  }

  console.log();
  console.log('='.repeat(60));
  console.log('Test complete!');
  console.log('='.repeat(60));
}

main();
