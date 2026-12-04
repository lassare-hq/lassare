/**
 * Unit tests for Lassare JavaScript/TypeScript SDK.
 *
 * Tests the client, types, and error handling for the JavaScript SDK.
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import {
  LassareClient,
  LassareError,
  Urgency,
  RequestStatus,
  type PauseRequest,
  type DecisionResponse,
} from '../../sdk/javascript/src';

// Mock fetch globally
global.fetch = vi.fn();

describe('LassareClient', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  describe('Initialization', () => {
    it('should initialize with valid API token', () => {
      const client = new LassareClient({
        apiUrl: 'https://api.example.com',
        apiToken: 'test-token-123',
        timeout: 60000,
      });

      expect(client).toBeInstanceOf(LassareClient);
    });

    it('should throw error without API token', () => {
      expect(() => {
        new LassareClient({
          apiToken: '',
        });
      }).toThrow('apiToken is required');
    });

    it('should strip trailing slash from API URL', () => {
      const client = new LassareClient({
        apiUrl: 'https://api.example.com/',
        apiToken: 'test-token',
      });

      // Test by making a request and checking the URL
      const mockResponse = {
        ok: true,
        json: async () => ({
          requestId: 'req_123',
          status: 'pending',
          createdAt: '2025-10-28T10:00:00Z',
          expiresAt: '2025-10-28T12:30:00Z',
        }),
      };
      (global.fetch as any).mockResolvedValueOnce(mockResponse);

      const request: PauseRequest = {
        title: 'Test',
        description: 'Test',
        assignee: 'email:test@example.com',
      };

      return client.pauseForHuman(request).then(() => {
        expect(global.fetch).toHaveBeenCalledWith(
          'https://api.example.com/v1/pause',
          expect.any(Object)
        );
      });
    });

    it('should use default values', () => {
      const client = new LassareClient({
        apiToken: 'test-token',
      });

      expect(client).toBeInstanceOf(LassareClient);
      // Default URL should be https://api.lassare.com
    });
  });

  describe('pauseForHuman', () => {
    it('should send pause request successfully', async () => {
      const mockResponse = {
        ok: true,
        json: async () => ({
          requestId: 'req_abc123',
          status: 'pending',
          createdAt: '2025-10-28T10:00:00Z',
          expiresAt: '2025-10-28T12:30:00Z',
        }),
      };
      (global.fetch as any).mockResolvedValueOnce(mockResponse);

      const client = new LassareClient({
        apiToken: 'test-token',
      });

      const request: PauseRequest = {
        title: 'Test decision',
        description: 'Test description',
        assignee: 'email:test@example.com',
        urgency: Urgency.STANDARD,
      };

      const response = await client.pauseForHuman(request);

      // Verify fetch was called correctly
      expect(global.fetch).toHaveBeenCalledWith(
        'https://api.lassare.com/v1/pause',
        expect.objectContaining({
          method: 'POST',
          headers: expect.objectContaining({
            'Authorization': 'Bearer test-token',
            'Content-Type': 'application/json',
          }),
          body: JSON.stringify(request),
        })
      );

      // Verify response
      expect(response.requestId).toBe('req_abc123');
      expect(response.status).toBe(RequestStatus.PENDING);
      expect(response.createdAt).toBe('2025-10-28T10:00:00Z');
      expect(response.expiresAt).toBe('2025-10-28T12:30:00Z');
    });

    it('should send pause request with all optional fields', async () => {
      const mockResponse = {
        ok: true,
        json: async () => ({
          requestId: 'req_xyz789',
          status: 'pending',
          createdAt: '2025-10-28T10:00:00Z',
          expiresAt: '2025-10-28T10:10:00Z',
        }),
      };
      (global.fetch as any).mockResolvedValueOnce(mockResponse);

      const client = new LassareClient({
        apiToken: 'test-token',
      });

      const request: PauseRequest = {
        title: 'Critical decision',
        description: 'Urgent approval needed',
        assignee: 'slack:C1234567890',
        urgency: Urgency.CRITICAL,
        projectId: 'proj_123',
        contextPayload: { amount: 50000, account: 'new' },
        metadata: { user_id: 'alice123' },
        piiFields: ['email', 'ssn'],
        callbackUrl: 'https://agent.example.com/webhook',
        callbackSecret: 'secret_abc',
        callbackEvents: ['decided', 'expired'],
        fallbackApprover: 'email:backup@example.com',
      };

      await client.pauseForHuman(request);

      // Verify all fields were sent
      const callBody = JSON.parse((global.fetch as any).mock.calls[0][1].body);
      expect(callBody.projectId).toBe('proj_123');
      expect(callBody.contextPayload.amount).toBe(50000);
      expect(callBody.metadata.user_id).toBe('alice123');
      expect(callBody.piiFields).toEqual(['email', 'ssn']);
      expect(callBody.callbackUrl).toBe('https://agent.example.com/webhook');
      expect(callBody.callbackSecret).toBe('secret_abc');
      expect(callBody.callbackEvents).toEqual(['decided', 'expired']);
      expect(callBody.fallbackApprover).toBe('email:backup@example.com');
    });

    it('should handle 400 validation error', async () => {
      const mockResponse = {
        ok: false,
        status: 400,
        json: async () => ({
          error: 'VALIDATION_ERROR',
          message: 'Title exceeds maximum length of 100 characters',
        }),
      };
      (global.fetch as any).mockResolvedValueOnce(mockResponse);

      const client = new LassareClient({
        apiToken: 'test-token',
      });

      const request: PauseRequest = {
        title: 'x'.repeat(200),
        description: 'Test',
        assignee: 'email:test@example.com',
      };

      await expect(client.pauseForHuman(request)).rejects.toThrow(LassareError);

      try {
        await client.pauseForHuman(request);
      } catch (error) {
        expect(error).toBeInstanceOf(LassareError);
        expect((error as LassareError).statusCode).toBe(400);
        expect((error as LassareError).errorCode).toBe('VALIDATION_ERROR');
        expect((error as LassareError).message).toContain('Title exceeds maximum length');
      }
    });

    it('should handle 401 unauthorized error', async () => {
      const mockResponse = {
        ok: false,
        status: 401,
        json: async () => ({
          error: 'UNAUTHORIZED',
          message: 'Invalid or expired JWT token',
        }),
      };
      (global.fetch as any).mockResolvedValueOnce(mockResponse);

      const client = new LassareClient({
        apiToken: 'invalid-token',
      });

      const request: PauseRequest = {
        title: 'Test',
        description: 'Test',
        assignee: 'email:test@example.com',
      };

      try {
        await client.pauseForHuman(request);
        expect.fail('Should have thrown error');
      } catch (error) {
        expect(error).toBeInstanceOf(LassareError);
        expect((error as LassareError).statusCode).toBe(401);
        expect((error as LassareError).errorCode).toBe('UNAUTHORIZED');
      }
    });

    it('should handle 403 forbidden error', async () => {
      const mockResponse = {
        ok: false,
        status: 403,
        json: async () => ({
          error: 'FORBIDDEN',
          message: 'Cross-tenant access denied',
          requestId: 'req_abc123',
        }),
      };
      (global.fetch as any).mockResolvedValueOnce(mockResponse);

      const client = new LassareClient({
        apiToken: 'test-token',
      });

      const request: PauseRequest = {
        title: 'Test',
        description: 'Test',
        assignee: 'email:test@example.com',
      };

      try {
        await client.pauseForHuman(request);
        expect.fail('Should have thrown error');
      } catch (error) {
        expect(error).toBeInstanceOf(LassareError);
        expect((error as LassareError).statusCode).toBe(403);
        expect((error as LassareError).errorCode).toBe('FORBIDDEN');
        expect((error as LassareError).requestId).toBe('req_abc123');
      }
    });

    it('should handle 500 internal server error', async () => {
      const mockResponse = {
        ok: false,
        status: 500,
        json: async () => ({
          error: 'INTERNAL_SERVER_ERROR',
          message: 'An unexpected error occurred',
        }),
      };
      (global.fetch as any).mockResolvedValueOnce(mockResponse);

      const client = new LassareClient({
        apiToken: 'test-token',
      });

      const request: PauseRequest = {
        title: 'Test',
        description: 'Test',
        assignee: 'email:test@example.com',
      };

      try {
        await client.pauseForHuman(request);
        expect.fail('Should have thrown error');
      } catch (error) {
        expect(error).toBeInstanceOf(LassareError);
        expect((error as LassareError).statusCode).toBe(500);
        expect((error as LassareError).errorCode).toBe('INTERNAL_SERVER_ERROR');
      }
    });

    it('should handle timeout', async () => {
      // Mock a timeout by never resolving the fetch promise
      (global.fetch as any).mockImplementationOnce(
        () => new Promise((resolve) => setTimeout(resolve, 100000))
      );

      const client = new LassareClient({
        apiToken: 'test-token',
        timeout: 100, // Very short timeout
      });

      const request: PauseRequest = {
        title: 'Test',
        description: 'Test',
        assignee: 'email:test@example.com',
      };

      try {
        await client.pauseForHuman(request);
        expect.fail('Should have thrown timeout error');
      } catch (error) {
        expect(error).toBeInstanceOf(LassareError);
        expect((error as LassareError).message).toContain('timeout');
        expect((error as LassareError).errorCode).toBe('TIMEOUT');
      }
    });

    it('should handle non-JSON error response', async () => {
      const mockResponse = {
        ok: false,
        status: 500,
        statusText: 'Internal Server Error',
        json: async () => {
          throw new Error('Not JSON');
        },
      };
      (global.fetch as any).mockResolvedValueOnce(mockResponse);

      const client = new LassareClient({
        apiToken: 'test-token',
      });

      const request: PauseRequest = {
        title: 'Test',
        description: 'Test',
        assignee: 'email:test@example.com',
      };

      try {
        await client.pauseForHuman(request);
        expect.fail('Should have thrown error');
      } catch (error) {
        expect(error).toBeInstanceOf(LassareError);
        expect((error as LassareError).statusCode).toBe(500);
        expect((error as LassareError).message).toContain('500');
      }
    });
  });

  describe('getRequestStatus', () => {
    it('should get pending request status', async () => {
      const mockResponse = {
        ok: true,
        json: async () => ({
          requestId: 'req_abc123',
          status: 'pending',
          createdAt: '2025-10-28T10:00:00Z',
          expiresAt: '2025-10-28T12:30:00Z',
        }),
      };
      (global.fetch as any).mockResolvedValueOnce(mockResponse);

      const client = new LassareClient({
        apiToken: 'test-token',
      });

      const response = await client.getRequestStatus('req_abc123');

      // Verify fetch was called correctly
      expect(global.fetch).toHaveBeenCalledWith(
        'https://api.lassare.com/v1/requests/req_abc123',
        expect.objectContaining({
          method: 'GET',
          headers: expect.objectContaining({
            'Authorization': 'Bearer test-token',
          }),
        })
      );

      // Verify response
      expect(response.requestId).toBe('req_abc123');
      expect(response.status).toBe(RequestStatus.PENDING);
      expect(response.decision).toBeUndefined();
      expect(response.decidedBy).toBeUndefined();
    });

    it('should get approved request status', async () => {
      const mockResponse = {
        ok: true,
        json: async () => ({
          requestId: 'req_abc123',
          status: 'approved',
          createdAt: '2025-10-28T10:00:00Z',
          expiresAt: '2025-10-28T12:30:00Z',
          decision: 'approved',
          decidedBy: 'alice@example.com',
          decidedAt: '2025-10-28T10:15:00Z',
          comment: 'Looks good, approved',
        }),
      };
      (global.fetch as any).mockResolvedValueOnce(mockResponse);

      const client = new LassareClient({
        apiToken: 'test-token',
      });

      const response = await client.getRequestStatus('req_abc123');

      expect(response.status).toBe(RequestStatus.APPROVED);
      expect(response.decision).toBe('approved');
      expect(response.decidedBy).toBe('alice@example.com');
      expect(response.decidedAt).toBe('2025-10-28T10:15:00Z');
      expect(response.comment).toBe('Looks good, approved');
    });

    it('should get rejected request status', async () => {
      const mockResponse = {
        ok: true,
        json: async () => ({
          requestId: 'req_abc123',
          status: 'rejected',
          createdAt: '2025-10-28T10:00:00Z',
          expiresAt: '2025-10-28T12:30:00Z',
          decision: 'rejected',
          decidedBy: 'bob@example.com',
          decidedAt: '2025-10-28T10:20:00Z',
          comment: 'Insufficient documentation',
        }),
      };
      (global.fetch as any).mockResolvedValueOnce(mockResponse);

      const client = new LassareClient({
        apiToken: 'test-token',
      });

      const response = await client.getRequestStatus('req_abc123');

      expect(response.status).toBe(RequestStatus.REJECTED);
      expect(response.decision).toBe('rejected');
      expect(response.decidedBy).toBe('bob@example.com');
      expect(response.comment).toBe('Insufficient documentation');
    });

    it('should get expired request status', async () => {
      const mockResponse = {
        ok: true,
        json: async () => ({
          requestId: 'req_abc123',
          status: 'expired',
          createdAt: '2025-10-28T10:00:00Z',
          expiresAt: '2025-10-28T12:30:00Z',
        }),
      };
      (global.fetch as any).mockResolvedValueOnce(mockResponse);

      const client = new LassareClient({
        apiToken: 'test-token',
      });

      const response = await client.getRequestStatus('req_abc123');

      expect(response.status).toBe(RequestStatus.EXPIRED);
      expect(response.decision).toBeUndefined();
      expect(response.decidedBy).toBeUndefined();
    });

    it('should handle 404 not found', async () => {
      const mockResponse = {
        ok: false,
        status: 404,
        json: async () => ({
          error: 'NOT_FOUND',
          message: 'Request ID not found',
        }),
      };
      (global.fetch as any).mockResolvedValueOnce(mockResponse);

      const client = new LassareClient({
        apiToken: 'test-token',
      });

      try {
        await client.getRequestStatus('req_nonexistent');
        expect.fail('Should have thrown error');
      } catch (error) {
        expect(error).toBeInstanceOf(LassareError);
        expect((error as LassareError).statusCode).toBe(404);
        expect((error as LassareError).errorCode).toBe('NOT_FOUND');
      }
    });

    it('should handle 403 cross-tenant access', async () => {
      const mockResponse = {
        ok: false,
        status: 403,
        json: async () => ({
          error: 'FORBIDDEN',
          message: 'Cross-tenant access denied',
          requestId: 'req_abc123',
        }),
      };
      (global.fetch as any).mockResolvedValueOnce(mockResponse);

      const client = new LassareClient({
        apiToken: 'test-token',
      });

      try {
        await client.getRequestStatus('req_abc123');
        expect.fail('Should have thrown error');
      } catch (error) {
        expect(error).toBeInstanceOf(LassareError);
        expect((error as LassareError).statusCode).toBe(403);
        expect((error as LassareError).errorCode).toBe('FORBIDDEN');
        expect((error as LassareError).message).toContain('Cross-tenant access denied');
      }
    });
  });

  describe('LassareError', () => {
    it('should create error with all properties', () => {
      const error = new LassareError('Test error message', {
        statusCode: 400,
        errorCode: 'TEST_ERROR',
        requestId: 'req_123',
      });

      expect(error.message).toBe('Test error message');
      expect(error.statusCode).toBe(400);
      expect(error.errorCode).toBe('TEST_ERROR');
      expect(error.requestId).toBe('req_123');
      expect(error.name).toBe('LassareError');
    });

    it('should create error with minimal properties', () => {
      const error = new LassareError('Simple error');

      expect(error.message).toBe('Simple error');
      expect(error.statusCode).toBeUndefined();
      expect(error.errorCode).toBeUndefined();
      expect(error.requestId).toBeUndefined();
    });

    it('should be instanceof Error', () => {
      const error = new LassareError('Test error');
      expect(error).toBeInstanceOf(Error);
    });
  });
});
