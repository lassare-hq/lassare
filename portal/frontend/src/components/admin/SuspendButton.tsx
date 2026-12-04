'use client';

/**
 * Suspend/Unsuspend Button Component
 *
 * Suspend/unsuspend buttons with confirmation.
 *
 * Features:
 * - Suspend active companies with reason
 * - Unsuspend suspended companies
 * - Confirmation modal with destructive action warning
 * - Email notification option
 * - Success/error feedback
 *
 * Security:
 * - Requires operator+ role (enforced by API)
 */

import React, { useState } from 'react';
import { App, Button, Modal, Form, Input, Checkbox } from 'antd';
import { StopOutlined, PlayCircleOutlined, WarningOutlined } from '@ant-design/icons';
import adminApi from '@/services/admin-api-client';

const { TextArea } = Input;

interface SuspendButtonProps {
  companyId: string;
  companyName: string;
  currentStatus: string;
  onSuccess?: () => void;
}

export const SuspendButton: React.FC<SuspendButtonProps> = ({
  companyId,
  companyName,
  currentStatus,
  onSuccess,
}) => {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [modalVisible, setModalVisible] = useState(false);
  const [notifyCustomer, setNotifyCustomer] = useState(true);

  const isSuspended = currentStatus === 'suspended';

  const handleSuspend = async () => {
    try {
      const values = await form.validateFields();

      setLoading(true);

      await adminApi.post(`/admin/companies/${companyId}/suspend`, {
        reason: values.reason.trim(),
        notify_customer: notifyCustomer,
      });

      message.success(`Company "${companyName}" has been suspended`);
      setModalVisible(false);
      form.resetFields();

      if (onSuccess) {
        onSuccess();
      }
    } catch (error: any) {
      // Validation errors are handled by form display
      if (error.errorFields) {
        return;
      }

      console.error('Failed to suspend company:', error);
      message.error('Failed to suspend company. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  const handleUnsuspend = async () => {
    setLoading(true);

    try {
      await adminApi.post(`/admin/companies/${companyId}/unsuspend`, {
        notify_customer: notifyCustomer,
      });

      message.success(`Company "${companyName}" has been unsuspended`);
      setModalVisible(false);

      if (onSuccess) {
        onSuccess();
      }
    } catch (error) {
      console.error('Failed to unsuspend company:', error);
      message.error('Failed to unsuspend company. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  const showConfirmationModal = () => {
    setModalVisible(true);
  };

  const handleCancel = () => {
    setModalVisible(false);
    form.resetFields();
  };

  return (
    <>
      {isSuspended ? (
        <Button type="primary" icon={<PlayCircleOutlined />} onClick={showConfirmationModal}>
          Unsuspend
        </Button>
      ) : (
        <Button danger icon={<StopOutlined />} onClick={showConfirmationModal}>
          Suspend
        </Button>
      )}

      <Modal
        title={
          isSuspended
            ? `Unsuspend Company - ${companyName}`
            : `Suspend Company - ${companyName}`
        }
        open={modalVisible}
        onOk={isSuspended ? handleUnsuspend : handleSuspend}
        onCancel={handleCancel}
        confirmLoading={loading}
        okText={isSuspended ? "Unsuspend Company" : "Suspend Company"}
        cancelText="Cancel"
        okButtonProps={{ danger: !isSuspended }}
        width={600}
      >
        {isSuspended ? (
          // Unsuspend confirmation
          <div>
            <p>Are you sure you want to unsuspend this company? This will restore full access to all services.</p>

            <div
              style={{
                marginTop: '16px',
                padding: '12px',
                backgroundColor: '#f0f2f5',
                borderRadius: '4px',
              }}
            >
              <strong>Effects of unsuspending</strong>:
              <ul style={{ marginTop: '8px', marginBottom: 0 }}>
                <li>All API access will be restored immediately</li>
                <li>Users will be able to log in and use the platform</li>
                <li>Usage tracking will resume</li>
              </ul>
            </div>

            <div style={{ marginTop: '16px' }}>
              <Checkbox
                checked={notifyCustomer}
                onChange={e => setNotifyCustomer(e.target.checked)}
              >
                Send email notification to company owner
              </Checkbox>
            </div>
          </div>
        ) : (
          // Suspend confirmation
          <div>
            <div
              style={{
                marginBottom: '16px',
                padding: '12px',
                backgroundColor: '#fff2e8',
                border: '1px solid #ffbb96',
                borderRadius: '4px',
              }}
            >
              <WarningOutlined style={{ color: '#fa8c16', marginRight: '8px' }} />
              <strong>Warning: This action will immediately block access</strong>
            </div>

            <p>Are you sure you want to suspend this company? This is a serious action that should only be taken for policy violations or abuse.</p>

            <div
              style={{
                marginTop: '16px',
                padding: '12px',
                backgroundColor: '#f0f2f5',
                borderRadius: '4px',
              }}
            >
              <strong>Effects of suspension</strong>:
              <ul style={{ marginTop: '8px', marginBottom: 0, paddingLeft: '20px' }}>
                <li>All API requests will be rejected immediately</li>
                <li>Users will be unable to log in to the platform</li>
                <li>Usage tracking will be paused</li>
              </ul>
            </div>

            <Form form={form} layout="vertical" style={{ marginTop: '16px' }}>
              <Form.Item
                label="Reason for Suspension"
                name="reason"
                rules={[
                  { required: true, message: 'Reason is required' },
                  { min: 10, message: 'Reason must be at least 10 characters' },
                ]}
                extra={
                  <span style={{ color: '#999', fontSize: '12px' }}>
                    <strong>Note:</strong> Min 10 chars. Recorded in audit log and may be shared with customer.
                  </span>
                }
              >
                <TextArea
                  placeholder="Explain why this company is being suspended (minimum 10 characters)"
                  rows={3}
                  maxLength={500}
                  showCount
                />
              </Form.Item>
            </Form>

            <div style={{ marginTop: '16px' }}>
              <Checkbox
                checked={notifyCustomer}
                onChange={e => setNotifyCustomer(e.target.checked)}
              >
                Send email notification to company owner
              </Checkbox>
            </div>
          </div>
        )}
      </Modal>
    </>
  );
};
