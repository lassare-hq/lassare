/**
 * Create Project Modal
 *
 * Modal for creating a new project with confirmation dialog.
 *
 * Features:
 * - Environment selection (staging/production)
 * - Project name validation
 * - Description (optional)
 * - Confirmation step
 */

'use client';

import React, { useState } from 'react';
import { Modal, Form, Input, Select, message, Typography, Space, App } from 'antd';
import { ExclamationCircleOutlined, ExperimentOutlined, RocketOutlined } from '@ant-design/icons';

const { TextArea } = Input;
const { Option } = Select;
const { Text } = Typography;

interface CreateProjectModalProps {
  visible: boolean;
  onClose: () => void;
  onSuccess: () => void;
}

interface ProjectFormValues {
  projectName: string;
  environmentId: string;
  description?: string;
}

export default function CreateProjectModal({
  visible,
  onClose,
  onSuccess,
}: CreateProjectModalProps): React.JSX.Element {
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const { modal } = App.useApp();  // Use App context for modal.confirm (Ant Design 5.x)

  const handleSubmit = async (values: ProjectFormValues) => {
    // Show confirmation for production environment
    if (values.environmentId === 'production') {
      const projectValues = { ...values };

      // Use modal.confirm from App.useApp() - this works properly in Ant Design 5.x
      modal.confirm({
        title: 'Create Production Project?',
        icon: <ExclamationCircleOutlined />,
        content: 'You are about to create a project in the production environment. Production projects handle live approval workflows. Make sure this is intentional.',
        okText: 'Create Production Project',
        okButtonProps: { danger: true },
        cancelText: 'Cancel',
        onOk: async () => {
          await createProject(projectValues);
        },
      });
    } else {
      await createProject(values);
    }
  };

  const createProject = async (_values: ProjectFormValues) => {
    setLoading(true);
    try {
      const { api } = await import('@/services/api-client');

      await api.post('/projects', {
        projectName: _values.projectName,
        environmentId: _values.environmentId,
        description: _values.description,
      });

      message.success(`Project "${_values.projectName}" created successfully`);
      form.resetFields();
      onSuccess();
    } catch (error: any) {
      if (error.response?.status === 400) {
        message.error(error.response.data.detail || 'Project name already exists');
      } else if (error.response?.status === 403) {
        message.error('You do not have permission to create projects in this environment');
      } else {
        message.error('Failed to create project');
      }
      console.error(error);
    } finally {
      setLoading(false);
    }
  };

  const handleCancel = () => {
    form.resetFields();
    onClose();
  };

  return (
    <Modal
      title="Create New Project"
      open={visible}
      onOk={() => form.submit()}
      onCancel={handleCancel}
      confirmLoading={loading}
      okText="Create Project"
      cancelText="Cancel"
      width={600}
    >
      <Form
        form={form}
        layout="vertical"
        onFinish={handleSubmit}
        initialValues={{ environmentId: 'staging' }}
      >
        <Form.Item
          label="Project Name"
          name="projectName"
          rules={[
            { required: true, message: 'Please enter a project name' },
            {
              min: 1,
              max: 100,
              message: 'Project name must be between 1 and 100 characters',
            },
            {
              pattern: /^[a-zA-Z0-9\s\-_]+$/,
              message: 'Only letters, numbers, spaces, hyphens, and underscores allowed',
            },
          ]}
          tooltip="Project name must be unique per company+environment"
        >
          <Input placeholder="e.g., Payment Processing" />
        </Form.Item>

        <Form.Item
          label="Environment"
          name="environmentId"
          rules={[{ required: true, message: 'Please select an environment' }]}
          tooltip="Choose the environment where this project will run"
        >
          <Select>
            <Option value="staging">
              <Space>
                <ExperimentOutlined style={{ color: '#1890ff' }} /> Staging
              </Space>
            </Option>
            <Option value="production">
              <Space>
                <RocketOutlined style={{ color: '#ff4d4f' }} /> Production
              </Space>
            </Option>
          </Select>
        </Form.Item>

        <Form.Item
          label="Description (Optional)"
          name="description"
          rules={[{ max: 500, message: 'Description must not exceed 500 characters' }]}
        >
          <TextArea
            rows={3}
            placeholder="e.g., Critical payment approval workflow for checkout process"
            showCount
            maxLength={500}
          />
        </Form.Item>

        <div
          style={{
            marginTop: '16px',
            padding: '12px',
            backgroundColor: '#f0f5ff',
            borderRadius: '4px',
          }}
        >
          <Text type="secondary" style={{ fontSize: '12px' }}>
            <strong>Note:</strong> Project names must be unique within each environment. You can
            have a project with the same name in staging and production.
          </Text>
        </div>
      </Form>
    </Modal>
  );
}
