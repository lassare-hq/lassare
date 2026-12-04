/**
 * Project Policies Page
 *
 * Displays and manages approval policies for a specific project.
 *
 * Features:
 * - List all policies for the project
 * - Add/Edit/Delete policies (admin only)
 * - Default policy indicator
 * - Urgency level display
 * - Approver assignment
 */

'use client';

import React, { useState, useEffect } from 'react';
import { useRouter, useParams } from 'next/navigation';
import {
  Typography,
  Space,
  Spin,
  App,
  Button,
} from 'antd';
import {
  FileProtectOutlined,
  ReloadOutlined,
  PlusOutlined,
} from '@ant-design/icons';

import { useAuth } from '@/contexts/AuthContext';
import { useBreadcrumb } from '@/app/(protected)/layout';
import PolicyList from '@/components/policies/PolicyList';
import api from '@/services/api-client';

const { Title, Paragraph } = Typography;

interface Project {
  projectId: string;
  projectName: string;
  environmentId: string;
}

export default function ProjectPoliciesPage(): React.JSX.Element | null {
  const router = useRouter();
  const params = useParams();
  const { user, isAuthenticated, isLoading: authLoading } = useAuth();
  const { message } = App.useApp();
  const { setItems: setBreadcrumbs } = useBreadcrumb();

  const [project, setProject] = useState<Project | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshTrigger, setRefreshTrigger] = useState(0);
  const [isAddModalOpen, setIsAddModalOpen] = useState(false);

  const projectId = params?.id as string;
  const isAdmin = user?.role === 'admin';

  // Redirect to signin if not authenticated
  useEffect(() => {
    if (!authLoading && !isAuthenticated) {
      router.push('/auth/signin');
    }
  }, [authLoading, isAuthenticated, router]);

  // Fetch project details
  useEffect(() => {
    if (isAuthenticated && projectId) {
      fetchProject();
    }
  }, [isAuthenticated, projectId]);

  // Set custom breadcrumbs when project is loaded
  useEffect(() => {
    if (project) {
      setBreadcrumbs([
        { title: 'Projects', href: '/projects' },
        { title: project.projectName, href: `/projects/${projectId}` },
        { title: 'Policies' },
      ]);
    }
  }, [project, projectId, setBreadcrumbs]);

  const fetchProject = async () => {
    setLoading(true);
    try {
      const response = await api.get<{
        project_id?: string;
        projectId?: string;
        project_name?: string;
        projectName?: string;
        environment_id?: string;
        environmentId?: string;
      }>(`/projects/${projectId}`);
      const data = response.data;
      setProject({
        projectId: data.project_id || data.projectId || '',
        projectName: data.project_name || data.projectName || '',
        environmentId: data.environment_id || data.environmentId || '',
      });
    } catch (error: any) {
      message.error('Failed to load project');
      console.error('Failed to load project:', error);
    } finally {
      setLoading(false);
    }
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
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <Title level={2} style={{ marginBottom: '8px' }}>
            <FileProtectOutlined style={{ marginRight: 8 }} /> Policies
          </Title>
          <Paragraph type="secondary" style={{ marginBottom: 0 }}>
            Configure approval policies for <strong>{project.projectName}</strong>.
          </Paragraph>
        </div>
        <div>
          <Space>
            <Button
              icon={<ReloadOutlined />}
              size="large"
              onClick={() => setRefreshTrigger(prev => prev + 1)}
              loading={loading}
            >
              Refresh
            </Button>
            {isAdmin && (
              <Button
                type="primary"
                icon={<PlusOutlined />}
                size="large"
                onClick={() => setIsAddModalOpen(true)}
                aria-label="Add policy"
              >
                Add Policy
              </Button>
            )}
          </Space>
        </div>
      </div>

      {/* Policy List */}
      <PolicyList
        projectId={projectId}
        onRefresh={() => setRefreshTrigger(prev => prev + 1)}
        onAdd={() => setIsAddModalOpen(true)}
        addModalOpen={isAddModalOpen}
        onAddModalClose={() => setIsAddModalOpen(false)}
      />
    </Space>
  );
}
