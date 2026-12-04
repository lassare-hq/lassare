/**
 * Project Settings Page
 *
 * Edit project configuration with loading states.
 *
 * Features:
 * - Edit project name and description
 * - Configure project settings (JSON editor or form)
 * - Promote configuration from staging to production (uses PromotionWizard)
 * - Delete project
 */

'use client';

import React, { useState, useEffect } from 'react';
import { useRouter, useParams } from 'next/navigation';
import {
  Card,
  Button,
  Form,
  Input,
  Typography,
  Space,
  Spin,
  Divider,
  Alert,
  Tag,
  App,
  Modal,
  Tooltip,
} from 'antd';
import {
  SaveOutlined,
  DeleteOutlined,
  ExclamationCircleOutlined,
  UploadOutlined,
  SettingOutlined,
  RocketOutlined,
} from '@ant-design/icons';

import { useAuth } from '@/contexts/AuthContext';
import { useBreadcrumb } from '@/app/(protected)/layout';
import PromotionValidationReport, {
  type PromotionValidationResult,
} from '@/components/projects/PromotionValidationReport';
import ProjectPromotionWizard from '@/components/projects/ProjectPromotionWizard';
import EnvironmentBadge from '@/components/EnvironmentBadge';
import api from '@/services/api-client';

const { Title, Text } = Typography;
const { TextArea } = Input;

interface Project {
  projectId: string;
  projectName: string;
  environmentId: string;
  description?: string;
  config: Record<string, any>;
  createdAt: string;
  updatedAt: string;
  configVersion?: number; // For optimistic locking
}

export default function ProjectSettingsPage(): React.JSX.Element | null {
  const router = useRouter();
  const params = useParams();
  const { user, isAuthenticated, isLoading: authLoading } = useAuth();
  const { modal, message } = App.useApp();
  const { setItems: setBreadcrumbs } = useBreadcrumb();

  const [form] = Form.useForm();
  const [project, setProject] = useState<Project | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [validationResult, setValidationResult] = useState<PromotionValidationResult | null>(null);
  const [validationModalVisible, setValidationModalVisible] = useState(false);
  const [promotionWizardVisible, setPromotionWizardVisible] = useState(false);
  const [policiesCount, setPoliciesCount] = useState<number>(0);

  const projectId = params?.id as string;

  // Redirect to signin if not authenticated
  React.useEffect(() => {
    if (!authLoading && !isAuthenticated) {
      router.push('/auth/signin');
    }
  }, [authLoading, isAuthenticated, router]);

  // Fetch project details
  useEffect(() => {
    if (isAuthenticated && projectId) {
      fetchProjectDetails();
      fetchPoliciesCount();
    }
  }, [isAuthenticated, projectId]);

  // Set breadcrumbs when project is loaded
  useEffect(() => {
    if (project) {
      setBreadcrumbs([
        { title: 'Projects', href: '/projects' },
        { title: project.projectName, href: `/projects/${projectId}` },
        { title: 'Settings' },
      ]);
    }
  }, [project, projectId, setBreadcrumbs]);

  const fetchPoliciesCount = async () => {
    try {
      const response = await api.get(`/projects/${projectId}/policies`);
      const policies = response.data.policies || response.data || [];
      setPoliciesCount(policies.length);
    } catch (error) {
      console.error('Failed to fetch policies:', error);
      setPoliciesCount(0);
    }
  };

  const fetchProjectDetails = async () => {
    setLoading(true);
    try {
      // Call real API endpoint
      const response = await api.get(`/projects/${projectId}`);

      // Map backend response to frontend Project interface
      const projectData = response.data;
      const loadedProject: Project = {
        projectId: projectData.project_id || projectData.projectId,
        projectName: projectData.project_name || projectData.projectName,
        environmentId: projectData.environment_id || projectData.environmentId,
        description: projectData.description,
        config: projectData.config || {},
        createdAt: projectData.created_at || projectData.createdAt,
        updatedAt: projectData.updated_at || projectData.updatedAt,
        configVersion: projectData.config_version || projectData.configVersion, // For optimistic locking
      };

      setProject(loadedProject);
      form.setFieldsValue({
        projectName: loadedProject.projectName,
        description: loadedProject.description,
      });
    } catch (error) {
      message.error('Failed to load project settings');
      console.error(error);
    } finally {
      setLoading(false);
    }
  };

  const handleSave = async (values: any) => {
    setSaving(true);
    try {
      // Call real API endpoint with optimistic locking
      await api.put(`/projects/${projectId}`, {
        projectName: values.projectName,
        description: values.description,
        configVersion: project?.configVersion, // Include for optimistic locking
      });

      message.success('Project settings saved successfully');
      fetchProjectDetails(); // Reload to get updated config_version
    } catch (error: any) {
      // Handle optimistic locking conflicts (409 Conflict)
      if (error.response?.status === 409) {
        message.error(
          'Project was modified by another user. Please reload the page and try again.',
          5,
        );
        fetchProjectDetails(); // Reload latest version
      } else if (error.response?.status === 400) {
        message.error(error.response.data.message || 'Invalid project settings');
      } else {
        message.error('Failed to save project settings');
      }
      console.error(error);
    } finally {
      setSaving(false);
    }
  };

  // Use PromotionWizard instead of simple confirm dialog
  const handlePromote = () => {
    if (project?.environmentId !== 'staging') {
      message.warning('Configuration promotion is only available for staging projects');
      return;
    }
    setPromotionWizardVisible(true);
  };

  // Handle successful promotion from wizard
  const handlePromotionSuccess = (productionProjectId: string) => {
    setPromotionWizardVisible(false);
    // Navigate to the new production project
    if (productionProjectId) {
      router.push(`/projects/${productionProjectId}/settings`);
    } else {
      router.push('/projects');
    }
  };

  const handleDelete = () => {
    modal.confirm({
      title: 'Delete Project',
      icon: <ExclamationCircleOutlined />,
      content: (
        <Space direction="vertical">
          <Text>
            Are you sure you want to delete <strong>{project?.projectName}</strong>?
          </Text>
          <Text type="danger">This action cannot be undone.</Text>
          <Text type="secondary">
            All project configuration and statistics will be permanently deleted.
          </Text>
        </Space>
      ),
      okText: 'Delete Project',
      okButtonProps: { danger: true },
      cancelText: 'Cancel',
      onOk: async () => {
        try {
          await api.delete(`/projects/${projectId}`);
          message.success('Project deleted successfully');
          router.push('/projects');
        } catch (error: any) {
          if (error.response?.status === 404) {
            message.error('Project not found');
          } else if (error.response?.status === 403) {
            message.error('You do not have permission to delete this project');
          } else {
            message.error('Failed to delete project');
          }
          console.error(error);
        }
      },
    });
  };

  if (authLoading || loading) {
    return (
      <div style={{ padding: '48px', textAlign: 'center' }}>
        <Spin size="large" />
      </div>
    );
  }

  if (!user || !project) {
    return null;
  }

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      {/* Page Header - Match styling with other settings pages */}
      <div>
        <Space align="center" size="middle">
          <Title level={2} style={{ marginBottom: 0 }}>
            <SettingOutlined /> Project Settings
          </Title>
          <EnvironmentBadge environmentId={project.environmentId as any} />
        </Space>
        <Text type="secondary" style={{ display: 'block', marginTop: '8px' }}>
          Manage settings for <strong>{project.projectName}</strong>
        </Text>
      </div>

      {/* Settings Form */}
        <Card>
          <Form form={form} layout="vertical" onFinish={handleSave}>
            <Form.Item
              label="Project Name"
              name="projectName"
              rules={[
                { required: true, message: 'Please enter a project name' },
                { min: 1, max: 100, message: 'Name must be 1-100 characters' },
              ]}
            >
              <Input placeholder="e.g., Payment Processing" />
            </Form.Item>

            <Form.Item
              label="Description"
              name="description"
              rules={[{ max: 500, message: 'Description must not exceed 500 characters' }]}
            >
              <TextArea rows={3} placeholder="Optional description" showCount maxLength={500} />
            </Form.Item>

            <Divider />

            <Space>
              <Button type="primary" htmlType="submit" icon={<SaveOutlined />} loading={saving}>
                Save Changes
              </Button>
              <Button onClick={() => router.push(`/projects/${projectId}`)}>Cancel</Button>
            </Space>
          </Form>
        </Card>

        {/* Advanced Actions */}
        <Card title="Advanced Actions">
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            {project.environmentId === 'staging' && (
              <>
                <div>
                  <Tooltip
                    title={
                      policiesCount === 0
                        ? 'Add at least one policy before promoting to production'
                        : 'Copy this staging configuration to production with approver mapping'
                    }
                  >
                    <Button
                      type="primary"
                      icon={<RocketOutlined />}
                      onClick={handlePromote}
                      disabled={saving || policiesCount === 0}
                    >
                      Promote to Production
                    </Button>
                  </Tooltip>
                  <div style={{ marginTop: '8px' }}>
                    <Text type="secondary" style={{ fontSize: '12px' }}>
                      {policiesCount === 0 ? (
                        <Text type="warning">No policies configured. Add at least one policy to enable promotion.</Text>
                      ) : (
                        'Copy this staging configuration to production with approver mapping'
                      )}
                    </Text>
                  </div>
                </div>
                <Divider />
              </>
            )}

            <div>
              <Button
                type="primary"
                danger
                icon={<DeleteOutlined />}
                onClick={handleDelete}
                disabled={saving}
              >
                Delete Project
              </Button>
              <div style={{ marginTop: '8px' }}>
                <Text type="danger" style={{ fontSize: '12px' }}>
                  Permanently delete this project and all its data
                </Text>
              </div>
            </div>
          </Space>
        </Card>

      {/* Validation Result Modal */}
      <Modal
        title="Configuration Promotion Validation"
        open={validationModalVisible}
        onCancel={() => setValidationModalVisible(false)}
        footer={null}
        width={800}
      >
        {validationResult && (
          <PromotionValidationReport
            validationResult={validationResult}
            onRetry={() => {
              setValidationModalVisible(false);
              handlePromote();
            }}
            onClose={() => setValidationModalVisible(false)}
          />
        )}
      </Modal>

      {/* Promotion Wizard Modal */}
      {project && (
        <ProjectPromotionWizard
          projectId={projectId}
          projectName={project.projectName}
          open={promotionWizardVisible}
          onCancel={() => setPromotionWizardVisible(false)}
          onSuccess={handlePromotionSuccess}
        />
      )}
    </Space>
  );
}
