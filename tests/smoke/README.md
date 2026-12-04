# Smoke Tests

Smoke tests verify that deployed systems are operational. These tests run **AFTER** deployment to catch deployment-specific issues that unit/integration tests miss.

## What Smoke Tests Check

### ✅ Deployment Issues (Not Caught by Unit Tests)
- Lambda functions are reachable via API Gateway
- Environment variables are configured correctly
- IAM permissions allow Lambda to access DynamoDB/SQS
- Cold start times are acceptable
- CORS headers are configured
- Authentication integrations work (Cognito, JWT)

### ❌ Business Logic (Covered by Integration Tests)
- Complete workflows (pause → approve → callback)
- Complex validation rules
- Multi-step user journeys

## Running Smoke Tests

### Locally (Against Dev Environment)

```bash
# Gateway smoke tests
pytest tests/smoke/test_gateway_smoke.py -v \
  --api-endpoint=https://api-dev.lassare.com \
  --test-api-key=<your-test-api-key>

# Portal smoke tests
pytest tests/smoke/test_portal_smoke.py -v \
  --portal-api-endpoint=https://portal-api-dev.lassare.com

# All smoke tests
pytest tests/smoke/ -v \
  --api-endpoint=https://api-dev.lassare.com \
  --portal-api-endpoint=https://portal-api-dev.lassare.com \
  --test-api-key=<your-test-api-key>
```

### In CI/CD (Automatic)

Smoke tests run automatically after deployment in GitHub Actions:

```yaml
- name: Run smoke tests
  run: |
    export API_ENDPOINT=$(terraform output -raw api_endpoint)
    export TEST_API_KEY=${{ secrets.DEV_TEST_API_KEY }}
    pytest tests/smoke/ -v --maxfail=1
```

## Test Organization

```
tests/smoke/
├── __init__.py                 # Package marker
├── conftest.py                 # Pytest fixtures (endpoints, auth)
├── test_gateway_smoke.py       # Gateway smoke tests
├── test_portal_smoke.py        # Portal smoke tests
└── README.md                   # This file
```

## Expected Results

### ✅ All Tests Pass
- Deployment successful
- System is operational
- Safe to promote to staging/production

### ❌ Tests Fail
- Deployment broken (rollback recommended)
- Check CloudWatch logs for Lambda errors
- Verify Terraform outputs are correct
- Check IAM permissions

## Common Failures

### 1. "Connection refused" or "Timeout"
**Cause:** API Gateway not configured or Lambda not attached
**Fix:** Verify Terraform applied successfully, check API Gateway integration

### 2. "401 Unauthorized" on health endpoint
**Cause:** API Gateway requires authentication on wrong endpoints
**Fix:** Update API Gateway authorizer configuration

### 3. "500 Internal Server Error"
**Cause:** Lambda error (missing env vars, IAM permissions, cold start timeout)
**Fix:** Check CloudWatch logs: `/aws/lambda/<function-name>`

### 4. "CORS headers missing"
**Cause:** CORS not configured in FastAPI or API Gateway
**Fix:** Verify CORSMiddleware configuration in main.py

### 5. "Response time >5 seconds"
**Cause:** Cold start too slow (large dependencies, no provisioned concurrency)
**Fix:** Consider Lambda warm-up, provisioned concurrency, or layer optimization

## Maintenance

### When to Update Smoke Tests

- ✅ New critical endpoints added (always add smoke test)
- ✅ Authentication method changes (update auth tests)
- ✅ New AWS integrations (add infrastructure tests)
- ❌ Business logic changes (use integration tests instead)
- ❌ Input validation changes (use unit tests instead)

### Time Budget

- Writing new smoke tests: **5 minutes per endpoint**
- Running smoke tests: **30-90 seconds total**
- Debugging failed smoke tests: **5-15 minutes**

**Rule of thumb:** If it takes >2 minutes to run, it's not a smoke test—it's an integration test.
