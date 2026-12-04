#!/bin/bash

# API Integration Validation Script
# Checks for common frontend/backend integration issues

set -e

# Use relative paths (script runs from portal/frontend/)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTEND_DIR="${SCRIPT_DIR}/src"
BACKEND_DIR="${SCRIPT_DIR}/../backend/src"

echo "================================================"
echo "API Integration Validation"
echo "================================================"
echo ""

# Track total issues
TOTAL_ISSUES=0

# ============================================================================
# 1. Check for mocked APIs
# ============================================================================
echo "1. Checking for mocked/commented API calls..."
echo "   Scanning: $FRONTEND_DIR"
echo ""

MOCK_FILES=$(find "$FRONTEND_DIR" -name "*.tsx" -o -name "*.ts" | xargs grep -l "setTimeout.*resolve\|TODO.*API\|Mock API" 2>/dev/null || true)

if [ -n "$MOCK_FILES" ]; then
  MOCK_COUNT=$(echo "$MOCK_FILES" | wc -l | xargs)
  echo "   ❌ Found $MOCK_COUNT files with mocked APIs:"
  echo "$MOCK_FILES" | while read file; do
    echo "      - $file"
    grep -n "setTimeout.*resolve\|TODO.*API\|Mock API" "$file" | head -3 | sed 's/^/        /'
  done
  TOTAL_ISSUES=$((TOTAL_ISSUES + MOCK_COUNT))
else
  echo "   ✅ No mocked APIs found"
fi
echo ""

# ============================================================================
# 2. Check for duplicate /v1 prefixes
# ============================================================================
echo "2. Checking for duplicate /v1 prefixes in API calls..."
echo "   (api client baseURL already includes /v1)"
echo ""

V1_FILES=$(find "$FRONTEND_DIR" -name "*.tsx" -o -name "*.ts" | xargs grep -l "api\.\(get\|post\|put\|delete\|patch\)(\\\`/v1/" 2>/dev/null || true)

if [ -n "$V1_FILES" ]; then
  V1_COUNT=$(echo "$V1_FILES" | wc -l | xargs)
  echo "   ❌ Found $V1_COUNT files with duplicate /v1 prefix:"
  echo "$V1_FILES" | while read file; do
    echo "      - $file"
    grep -n "api\.\(get\|post\|put\|delete\|patch\)(\\\`/v1/" "$file" | sed 's/^/        /'
  done
  TOTAL_ISSUES=$((TOTAL_ISSUES + V1_COUNT))
else
  echo "   ✅ No duplicate /v1 prefixes found"
fi
echo ""

# ============================================================================
# 3. Extract all API endpoints called by frontend
# ============================================================================
echo "3. Extracting all API endpoints called by frontend..."
echo ""

FRONTEND_ENDPOINTS=$(find "$FRONTEND_DIR" -name "*.tsx" -o -name "*.ts" | \
  xargs grep -oh "api\.\(get\|post\|put\|delete\|patch\)(\\\`[^']*" 2>/dev/null | \
  sed "s/api\.\(get\|post\|put\|delete\|patch\)(\\\`//" | \
  sed 's/\${[^}]*}/:id/g' | \
  sort -u || true)

if [ -n "$FRONTEND_ENDPOINTS" ]; then
  ENDPOINT_COUNT=$(echo "$FRONTEND_ENDPOINTS" | wc -l | xargs)
  echo "   Found $ENDPOINT_COUNT unique API endpoints:"
  echo "$FRONTEND_ENDPOINTS" | sed 's/^/      /'
else
  echo "   ⚠️  No API endpoints found (this is suspicious)"
fi
echo ""

# ============================================================================
# 4. Check backend routes exist
# ============================================================================
echo "4. Checking if backend routes exist..."
echo "   Scanning: $BACKEND_DIR/api/*.py"
echo ""

BACKEND_ROUTES=$(grep -rh "@router\.\(get\|post\|put\|delete\|patch\)" "$BACKEND_DIR/api/" | \
  sed 's/@router\.\(get\|post\|put\|delete\|patch\)("\([^"]*\)".*/\2/' | \
  sed 's/{\([^}]*\)}/:id/g' | \
  sort -u || true)

echo "   Backend routes found:"
echo "$BACKEND_ROUTES" | sed 's/^/      /'
echo ""

# ============================================================================
# 5. Check for common field name mismatches
# ============================================================================
echo "5. Checking for common field name mismatches..."
echo ""

# Note: .data.approvers is correct (backend returns "approvers" field)
MISMATCH_FILES=$(find "$FRONTEND_DIR" -name "*.tsx" -o -name "*.ts" | \
  xargs grep -l "\.data\.daily_requests\|\.data\.monthly_requests\|\.data\.contextPayload" 2>/dev/null || true)

if [ -n "$MISMATCH_FILES" ]; then
  MISMATCH_COUNT=$(echo "$MISMATCH_FILES" | wc -l | xargs)
  echo "   ❌ Found $MISMATCH_COUNT files with potentially incorrect field names:"
  echo "$MISMATCH_FILES" | while read file; do
    echo "      - $file"
    grep -n "\.data\.daily_requests\|\.data\.monthly_requests\|\.data\.contextPayload" "$file" | sed 's/^/        /'
  done
  echo ""
  echo "   Common mismatches:"
  echo "      daily_requests → currentPeriod.totalRequests"
  echo "      monthly_requests → currentPeriod.totalRequests"
  echo "      contextPayload → payload"
  TOTAL_ISSUES=$((TOTAL_ISSUES + MISMATCH_COUNT))
else
  echo "   ✅ No common field name mismatches found"
fi
echo ""

# ============================================================================
# 6. Summary
# ============================================================================
echo "================================================"
echo "SUMMARY"
echo "================================================"
echo ""
echo "Total files scanned: $(find "$FRONTEND_DIR" -name "*.tsx" -o -name "*.ts" | wc -l | xargs)"
echo "Total issues found: $TOTAL_ISSUES"
echo ""

if [ $TOTAL_ISSUES -eq 0 ]; then
  echo "✅ All checks passed!"
  exit 0
else
  echo "❌ Found $TOTAL_ISSUES issues - please review and fix"
  echo ""
  echo "Run this script again after fixes to verify."
  exit 1
fi
