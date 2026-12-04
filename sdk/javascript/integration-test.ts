/**
 * REAL Integration Test for JavaScript SDK
 *
 * This test calls the ACTUAL Gateway API (not mocked) to verify:
 * 1. SDK can make real requests
 * 2. Response includes `assignees` field
 * 3. SDK parses the response correctly
 *
 * Usage:
 *   LASSARE_API_TOKEN=your-jwt-token \
 *   LASSARE_PROJECT_ID=proj_xxx \
 *   LASSARE_POLICY_ID=pol_xxx \
 *   npm run test:integration
 */

import { LassareClient } from './src/client';
import { Urgency } from './src/types';
import type { DecisionResponse } from './src/types';

async function runIntegrationTest() {
  console.log('🧪 Starting REAL Integration Test for JavaScript SDK\n');

  // Get config from environment
  const apiToken = process.env.LASSARE_API_TOKEN;
  const projectId = process.env.LASSARE_PROJECT_ID;
  const policyId = process.env.LASSARE_POLICY_ID;
  const apiUrl = process.env.LASSARE_API_URL || 'https://api-dev.lassare.com';

  if (!apiToken || !projectId || !policyId) {
    console.error('❌ Missing required environment variables:');
    console.error('   LASSARE_API_TOKEN - JWT token');
    console.error('   LASSARE_PROJECT_ID - Project ID (e.g., proj_xxx)');
    console.error('   LASSARE_POLICY_ID - Policy ID (e.g., pol_xxx)');
    console.error('   LASSARE_API_URL - (optional, defaults to dev)');
    process.exit(1);
  }

  console.log(`📍 API URL: ${apiUrl}`);
  console.log(`📦 Project ID: ${projectId}`);
  console.log(`📋 Policy ID: ${policyId}\n`);

  try {
    // Initialize client
    console.log('1️⃣  Initializing LassareClient...');
    const client = new LassareClient({
      apiUrl,
      apiToken,
      timeout: 30000,
    });
    console.log('   ✅ Client initialized\n');

    // Create pause request
    console.log('2️⃣  Calling pause_for_human (POST /v1/pause)...');
    const response: DecisionResponse = await client.pauseForHuman({
      projectId,
      policyId,
      payload: {
        test: 'integration_test',
        timestamp: new Date().toISOString(),
        source: 'javascript_sdk_integration_test',
      },
      title: '[TEST] JavaScript SDK Integration Test',
      description: 'Automated integration test for JavaScript SDK - verifying assignees field',
      urgency: Urgency.STANDARD,
    });

    console.log('   ✅ Request successful!\n');

    // Verify response structure
    console.log('3️⃣  Verifying response structure...');

    const requiredFields = ['requestId', 'status', 'createdAt', 'expiresAt'];
    const missingFields = requiredFields.filter(field => !(field in response));

    if (missingFields.length > 0) {
      throw new Error(`Missing required fields: ${missingFields.join(', ')}`);
    }
    console.log('   ✅ All required fields present');

    // Check assignees field (CRITICAL)
    console.log('\n4️⃣  Checking assignees field...');
    if (!('assignees' in response)) {
      throw new Error('❌ CRITICAL: assignees field is MISSING from response!');
    }
    console.log('   ✅ assignees field exists');

    if (!Array.isArray(response.assignees)) {
      throw new Error(`❌ assignees is not an array: ${typeof response.assignees}`);
    }
    console.log(`   ✅ assignees is an array with ${response.assignees?.length || 0} items`);

    // Display full response
    console.log('\n📄 Full Response:');
    console.log(JSON.stringify(response, null, 2));

    // Test get_request_status
    console.log('\n5️⃣  Testing getRequestStatus...');
    const status = await client.getRequestStatus(response.requestId);
    console.log(`   ✅ Status retrieved: ${status.status}`);

    if (!('assignees' in status)) {
      console.warn('   ⚠️  WARNING: assignees field missing from getRequestStatus response');
    } else {
      console.log(`   ✅ assignees field present in status response`);
    }

    // Summary
    console.log('\n' + '='.repeat(60));
    console.log('✅ INTEGRATION TEST PASSED!');
    console.log('='.repeat(60));
    console.log(`Request ID: ${response.requestId}`);
    console.log(`Status: ${response.status}`);
    console.log(`Assignees: ${response.assignees?.join(', ') || 'none'}`);
    console.log(`Created: ${response.createdAt}`);
    console.log(`Expires: ${response.expiresAt}`);
    console.log('='.repeat(60));

    process.exit(0);

  } catch (error: any) {
    console.error('\n' + '='.repeat(60));
    console.error('❌ INTEGRATION TEST FAILED!');
    console.error('='.repeat(60));
    console.error(`Error: ${error.message}`);
    if (error.statusCode) {
      console.error(`Status Code: ${error.statusCode}`);
    }
    if (error.errorCode) {
      console.error(`Error Code: ${error.errorCode}`);
    }
    console.error('='.repeat(60));
    console.error('\nFull error:');
    console.error(error);
    process.exit(1);
  }
}

// Run the test
runIntegrationTest();
