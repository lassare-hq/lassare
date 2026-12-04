import { describe, it, expect, vi, beforeEach } from 'vitest';

/**
 * Mock WebSocket that captures sent messages and lets us simulate server responses.
 */
class MockWebSocket {
  onopen: (() => void) | null = null;
  onclose: ((event: any) => void) | null = null;
  onerror: ((event: any) => void) | null = null;
  onmessage: ((event: any) => void) | null = null;
  readyState = 1; // OPEN
  sent: any[] = [];

  send(data: string) {
    this.sent.push(JSON.parse(data));
  }

  close() {
    this.readyState = 3;
  }

  simulateMessage(data: any) {
    this.onmessage?.({ data: JSON.stringify(data) });
  }

  simulateOpen() {
    this.onopen?.();
  }
}

let mockWs: MockWebSocket;

// Intercept require('ws') so the Node.js path returns our mock
const _origRequire = globalThis.require;
const _module = await import('module');
const _realRequire = _module.default.prototype.require;
_module.default.prototype.require = function (id: string) {
  if (id === 'ws') {
    return { WebSocket: function () { return mockWs; } };
  }
  return _realRequire.apply(this, arguments);
};

import { LassareWebSocketClient } from './websocket-client';

function createClient(): LassareWebSocketClient {
  return new LassareWebSocketClient({
    wsUrl: 'wss://test.example.com',
    apiKey: 'lsk_test_key',
    heartbeatInterval: 60000,
  });
}

async function connectClient(client: LassareWebSocketClient): Promise<void> {
  const p = client.connect();
  mockWs.simulateOpen();
  await p;
}

describe('LassareWebSocketClient', () => {
  beforeEach(() => {
    mockWs = new MockWebSocket();
  });

  describe('single request - resolved with id: null (normal async flow)', () => {
    it('should resolve correctly when only one request is in flight', async () => {
      const client = createClient();
      await connectClient(client);

      const decisionPromise = client.pauseForHuman({
        projectId: 'proj_1',
        policyId: 'pol_1',
        payload: { action: 'deploy' },
        title: 'Approve deploy',
      });

      const msgId = mockWs.sent[0].id;

      // Server acks with created
      mockWs.simulateMessage({
        type: 'created',
        id: msgId,
        payload: { request_id: 'req_123', status: 'pending' },
      });

      // Async approval arrives with id: null (as Gateway always does)
      mockWs.simulateMessage({
        type: 'resolved',
        id: null,
        payload: {
          request_id: 'req_123',
          status: 'approved',
          decided_by: 'alice@example.com',
          decided_at: '2026-03-03T10:00:00Z',
        },
      });

      const decision = await decisionPromise;
      expect(decision.requestId).toBe('req_123');
      expect(decision.status).toBe('approved');
      expect(decision.decidedBy).toBe('alice@example.com');

      await client.disconnect();
    });
  });

  describe('concurrent requests - resolved with id: null', () => {
    it('should only resolve the matching request, not all pending', async () => {
      const client = createClient();
      await connectClient(client);

      const decision1Promise = client.pauseForHuman({
        projectId: 'proj_1',
        policyId: 'pol_1',
        payload: { action: 'deploy-staging' },
        title: 'Approve staging deploy',
      });

      const decision2Promise = client.pauseForHuman({
        projectId: 'proj_2',
        policyId: 'pol_2',
        payload: { action: 'deploy-prod' },
        title: 'Approve prod deploy',
      });

      expect(mockWs.sent).toHaveLength(2);
      const msg1Id = mockWs.sent[0].id;
      const msg2Id = mockWs.sent[1].id;

      // Server acks both
      mockWs.simulateMessage({
        type: 'created',
        id: msg1Id,
        payload: { request_id: 'req_AAA', status: 'pending' },
      });
      mockWs.simulateMessage({
        type: 'created',
        id: msg2Id,
        payload: { request_id: 'req_BBB', status: 'pending' },
      });

      // Only request A gets approved
      mockWs.simulateMessage({
        type: 'resolved',
        id: null,
        payload: {
          request_id: 'req_AAA',
          status: 'approved',
          decided_by: 'alice@example.com',
          decided_at: '2026-03-03T10:00:00Z',
          comment: 'Looks good',
        },
      });

      // Request 1 resolves correctly
      const decision1 = await decision1Promise;
      expect(decision1.requestId).toBe('req_AAA');
      expect(decision1.status).toBe('approved');

      // Request 2 must still be pending
      const result = await Promise.race([
        decision2Promise.then((d) => ({ resolved: true, decision: d })),
        new Promise<{ resolved: false }>((r) => setTimeout(() => r({ resolved: false }), 100)),
      ]);
      expect(result.resolved).toBe(false);

      // Now resolve request 2
      mockWs.simulateMessage({
        type: 'resolved',
        id: null,
        payload: {
          request_id: 'req_BBB',
          status: 'rejected',
          decided_by: 'bob@example.com',
          decided_at: '2026-03-03T10:05:00Z',
          comment: 'Not ready',
        },
      });

      const decision2 = await decision2Promise;
      expect(decision2.requestId).toBe('req_BBB');
      expect(decision2.status).toBe('rejected');
      expect(decision2.decidedBy).toBe('bob@example.com');

      await client.disconnect();
    });

    it('should handle three concurrent requests resolved in reverse order', async () => {
      const client = createClient();
      await connectClient(client);

      const promises = ['A', 'B', 'C'].map((label) =>
        client.pauseForHuman({
          projectId: `proj_${label}`,
          policyId: `pol_${label}`,
          payload: { action: `action-${label}` },
          title: `Request ${label}`,
        })
      );

      expect(mockWs.sent).toHaveLength(3);
      const msgIds = mockWs.sent.map((m) => m.id);

      // Server acks all three
      ['req_A', 'req_B', 'req_C'].forEach((reqId, i) => {
        mockWs.simulateMessage({
          type: 'created',
          id: msgIds[i],
          payload: { request_id: reqId, status: 'pending' },
        });
      });

      // Resolve in reverse order: C, then A, then B
      mockWs.simulateMessage({
        type: 'resolved',
        id: null,
        payload: { request_id: 'req_C', status: 'approved', decided_by: 'charlie' },
      });

      const decisionC = await promises[2];
      expect(decisionC.requestId).toBe('req_C');

      // A and B still pending
      for (const idx of [0, 1]) {
        const r = await Promise.race([
          promises[idx].then(() => 'resolved'),
          new Promise<string>((r) => setTimeout(() => r('pending'), 50)),
        ]);
        expect(r).toBe('pending');
      }

      mockWs.simulateMessage({
        type: 'resolved',
        id: null,
        payload: { request_id: 'req_A', status: 'rejected', decided_by: 'alice' },
      });

      const decisionA = await promises[0];
      expect(decisionA.requestId).toBe('req_A');
      expect(decisionA.status).toBe('rejected');

      // B still pending
      const bStatus = await Promise.race([
        promises[1].then(() => 'resolved'),
        new Promise<string>((r) => setTimeout(() => r('pending'), 50)),
      ]);
      expect(bStatus).toBe('pending');

      mockWs.simulateMessage({
        type: 'resolved',
        id: null,
        payload: { request_id: 'req_B', status: 'approved', decided_by: 'bob' },
      });

      const decisionB = await promises[1];
      expect(decisionB.requestId).toBe('req_B');
      expect(decisionB.status).toBe('approved');

      await client.disconnect();
    });
  });

  describe('resolved with id present (synchronous response path)', () => {
    it('should still work when server echoes the message id', async () => {
      const client = createClient();
      await connectClient(client);

      const decisionPromise = client.pauseForHuman({
        projectId: 'proj_1',
        policyId: 'pol_1',
        payload: { action: 'deploy' },
        title: 'Approve',
      });

      const msgId = mockWs.sent[0].id;

      // Server acks
      mockWs.simulateMessage({
        type: 'created',
        id: msgId,
        payload: { request_id: 'req_X', status: 'pending' },
      });

      // Server sends resolved WITH the client message id (hypothetical fast path)
      mockWs.simulateMessage({
        type: 'resolved',
        id: msgId,
        payload: {
          request_id: 'req_X',
          status: 'approved',
          decided_by: 'admin',
        },
      });

      const decision = await decisionPromise;
      expect(decision.requestId).toBe('req_X');
      expect(decision.status).toBe('approved');

      await client.disconnect();
    });
  });

  describe('resolved with unknown request_id', () => {
    it('should silently ignore resolved for an unknown request_id', async () => {
      const client = createClient();
      await connectClient(client);

      const decisionPromise = client.pauseForHuman({
        projectId: 'proj_1',
        policyId: 'pol_1',
        payload: { action: 'deploy' },
        title: 'Approve',
      });

      const msgId = mockWs.sent[0].id;

      mockWs.simulateMessage({
        type: 'created',
        id: msgId,
        payload: { request_id: 'req_REAL', status: 'pending' },
      });

      // Stale/unknown resolved arrives — should be ignored
      mockWs.simulateMessage({
        type: 'resolved',
        id: null,
        payload: {
          request_id: 'req_UNKNOWN',
          status: 'approved',
          decided_by: 'ghost',
        },
      });

      // Our real request should still be pending
      const result = await Promise.race([
        decisionPromise.then(() => 'resolved'),
        new Promise<string>((r) => setTimeout(() => r('pending'), 100)),
      ]);
      expect(result).toBe('pending');

      // Now resolve the real one
      mockWs.simulateMessage({
        type: 'resolved',
        id: null,
        payload: { request_id: 'req_REAL', status: 'approved', decided_by: 'alice' },
      });

      const decision = await decisionPromise;
      expect(decision.requestId).toBe('req_REAL');

      await client.disconnect();
    });
  });

  describe('createApprovalRequest (non-blocking)', () => {
    it('should resolve on created, not wait for resolved', async () => {
      const client = createClient();
      await connectClient(client);

      const responsePromise = client.createApprovalRequest({
        projectId: 'proj_1',
        policyId: 'pol_1',
        payload: { action: 'deploy' },
        title: 'Approve',
      });

      const msgId = mockWs.sent[0].id;

      // Server acks with created — should resolve immediately
      mockWs.simulateMessage({
        type: 'created',
        id: msgId,
        payload: { request_id: 'req_NB', status: 'pending' },
      });

      const response = await responsePromise;
      expect(response.requestId).toBe('req_NB');
      expect(response.status).toBe('pending');

      await client.disconnect();
    });
  });

});
