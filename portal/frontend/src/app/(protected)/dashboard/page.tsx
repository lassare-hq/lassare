/**
 * Dashboard Page
 *
 * Main landing page after signin.
 *
 * Features:
 * - Environment selector (filtered by user access)
 * - Quick stats (pending approvals, requests today, approval rate, webhook health)
 * - Hero card for most active project + card grid for others
 * - Alerts and warnings
 * - Context-sensitive quick actions
 */

'use client';

import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { useRouter } from 'next/navigation';
import {
  Card,
  Button,
  Typography,
  Space,
  Row,
  Col,
  Statistic,
  Tag,
  Alert,
  Select,
  Skeleton,
  Badge,
  Tooltip,
  Empty,
  Steps,
  Progress,
} from 'antd';
import {
  AuditOutlined,
  PlusOutlined,
  SafetyOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
  ExclamationCircleOutlined,
  WarningOutlined,
  ProjectOutlined,
  RocketOutlined,
  ExperimentOutlined,
  TeamOutlined,
  UserAddOutlined,
  ArrowRightOutlined,
  PushpinFilled,
  KeyOutlined,
  FileProtectOutlined,
  SendOutlined,
} from '@ant-design/icons';

import { useAuth } from '@/contexts/AuthContext';
import EnvironmentBadge from '@/components/EnvironmentBadge';
import CoderDashboard from '@/components/dashboard/CoderDashboard';
import api from '@/services/api-client';
import { useTimezone } from '@/hooks/useTimezone';

const { Title, Text, Paragraph } = Typography;

interface ProjectSummary {
  projectId: string;
  projectName: string;
  description: string | null;
  environmentId: string;
  requestsToday: number;
  pendingCount: number;
  lastActivity: string | null;
}

interface DashboardAlert {
  alertType: 'warning' | 'error' | 'info';
  message: string;
  actionUrl?: string;
  actionLabel?: string;
}

interface OnboardingStatus {
  environment: string;
  hasProject: boolean;
  hasApprover: boolean;
  hasPolicy: boolean;
  hasApiKey: boolean;
  hasFirstRequest: boolean;
}

interface DashboardStats {
  environment: string;
  availableEnvironments: string[];
  pendingApprovals: number;
  requestsToday: number;
  approvalRate7d: number;
  webhookHealth: 'ok' | 'warning' | 'error';
  webhookFailures24h: number;
  pendingTeamInvitations: number | null;  // Admin only
  pendingApproverVerifications: number | null;  // Admin only
  projects: ProjectSummary[];
  alerts: DashboardAlert[];
  onboarding?: OnboardingStatus | null;
}

interface UserPreferences {
  dashboardEnvironment: string | null;
  pinnedProjectIds: string[] | null;
}

export default function DashboardPage(): React.JSX.Element | null {
  const router = useRouter();
  const { user, isAuthenticated, isLoading, isCoder } = useAuth();
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [loadingStats, setLoadingStats] = useState(true);
  const [preferences, setPreferences] = useState<UserPreferences | null>(null);
  const [preferencesLoaded, setPreferencesLoaded] = useState(false);
  const [selectedEnvironment, setSelectedEnvironment] = useState<string | null>(null);
  const mfaEnabled = user?.mfaEnabled ?? null;
  const [mfaBannerDismissed, setMfaBannerDismissed] = useState(false);

  // Timezone formatting
  const { formatRelative, context: tzContext, isInherited: isInheritedTz } = useTimezone();

  // Redirect to signin if not authenticated
  React.useEffect(() => {
    if (!isLoading && !isAuthenticated) {
      router.push('/auth/signin');
    }
  }, [isLoading, isAuthenticated, router]);

  // Fetch user preferences on mount
  useEffect(() => {
    const fetchPreferences = async () => {
      if (!isAuthenticated) return;

      try {
        const response = await api.get<{ preferences: UserPreferences }>('/users/me/preferences');
        const prefs = response.data?.preferences || { dashboardEnvironment: null, pinnedProjectIds: null };
        setPreferences(prefs);

        // Set initial environment from preferences
        if (prefs.dashboardEnvironment) {
          setSelectedEnvironment(prefs.dashboardEnvironment);
        }
      } catch (error) {
        console.log('Failed to fetch preferences:', error);
      } finally {
        setPreferencesLoaded(true);
      }
    };

    fetchPreferences();
  }, [isAuthenticated]);

  // Fetch dashboard stats
  const fetchDashboardStats = useCallback(async (environment?: string) => {
    if (!isAuthenticated) return;

    setLoadingStats(true);
    try {
      const params = environment ? { environment } : {};
      const response = await api.get<DashboardStats>('/dashboard/stats', { params });
      const data = response.data;

      setStats(data);

      // Update selected environment from response if not set
      if (!selectedEnvironment && data?.environment) {
        setSelectedEnvironment(data.environment);
      }

      // Check MFA banner dismissal
      const dismissed = localStorage.getItem('mfa_banner_dismissed');
      setMfaBannerDismissed(dismissed === 'true');
    } catch (error) {
      console.error('Failed to fetch dashboard stats:', error);
      setStats(null);
    } finally {
      setLoadingStats(false);
    }
  }, [isAuthenticated, selectedEnvironment]);

  // Initial fetch and refetch on environment change
  // Wait for preferences to load to ensure we use the saved environment preference
  useEffect(() => {
    if (!preferencesLoaded) return;
    fetchDashboardStats(selectedEnvironment || undefined);
  }, [preferencesLoaded, selectedEnvironment, fetchDashboardStats]);

  // Handle environment change
  const handleEnvironmentChange = async (newEnvironment: string) => {
    setSelectedEnvironment(newEnvironment);

    // Save preference to backend
    try {
      await api.put('/users/me/preferences', {
        preferences: { dashboardEnvironment: newEnvironment },
      });
    } catch (error) {
      console.log('Failed to save preference:', error);
    }
  };

  const dismissMFABanner = () => {
    setMfaBannerDismissed(true);
    localStorage.setItem('mfa_banner_dismissed', 'true');
  };

  // Get webhook health icon and color
  const getWebhookHealthDisplay = (health: string, failures: number) => {
    switch (health) {
      case 'ok':
        return {
          icon: <CheckCircleOutlined />,
          color: '#52c41a',
          text: 'Healthy',
        };
      case 'warning':
        return {
          icon: <WarningOutlined />,
          color: '#faad14',
          text: `${failures} failures`,
        };
      case 'error':
        return {
          icon: <ExclamationCircleOutlined />,
          color: '#ff4d4f',
          text: `${failures} failures`,
        };
      default:
        return {
          icon: <CheckCircleOutlined />,
          color: '#52c41a',
          text: 'Healthy',
        };
    }
  };

  // Sort projects: pinned first, then by last activity (most recently touched)
  const sortedProjects = useMemo(() => {
    if (!stats?.projects) return [];

    const projects = [...stats.projects];
    const pinnedSet = new Set(preferences?.pinnedProjectIds || []);

    projects.sort((a, b) => {
      const aIsPinned = pinnedSet.has(a.projectId);
      const bIsPinned = pinnedSet.has(b.projectId);

      // Pinned projects come first
      if (aIsPinned && !bIsPinned) return -1;
      if (!aIsPinned && bIsPinned) return 1;

      // Get effective activity date (lastActivity)
      const aDate = a.lastActivity ? new Date(a.lastActivity).getTime() : 0;
      const bDate = b.lastActivity ? new Date(b.lastActivity).getTime() : 0;

      // Both have no activity - keep original order
      if (aDate === 0 && bDate === 0) return 0;
      // Projects with activity come before those without
      if (aDate === 0) return 1;
      if (bDate === 0) return -1;
      // Most recent first
      return bDate - aDate;
    });

    return projects;
  }, [stats?.projects, preferences?.pinnedProjectIds]);

  // Get project status styling based on activity
  const getProjectStatusStyle = (project: ProjectSummary): React.CSSProperties => {
    if (project.pendingCount > 0) {
      // Warning - has pending approvals (subtle yellow tint)
      return { background: 'linear-gradient(135deg, #fffbe6 0%, #fff 100%)' };
    }
    if (project.requestsToday > 0) {
      // Active today (subtle green tint)
      return { background: 'linear-gradient(135deg, #f6ffed 0%, #fff 100%)' };
    }
    // Idle - no special styling
    return { background: 'linear-gradient(135deg, #fafafa 0%, #fff 100%)' };
  };

  if (isLoading) {
    return (
      <div style={{ padding: '48px', textAlign: 'center' }}>
        <Text>Loading...</Text>
      </div>
    );
  }

  if (!user) {
    return null;
  }

  // Show simplified dashboard for coders
  if (isCoder()) {
    return <CoderDashboard />;
  }

  const webhookHealth = stats
    ? getWebhookHealthDisplay(stats.webhookHealth, stats.webhookFailures24h)
    : null;

  return (
    <div style={{ padding: '24px' }}>
      <Space direction="vertical" size="large" style={{ width: '100%' }}>
        {/* Header with Environment Selector */}
        <Row justify="space-between" align="middle">
          <Col>
            <Space align="center" style={{ marginBottom: '8px' }}>
              <Title level={2} style={{ margin: 0 }}>
                {!stats
                  ? `Welcome, ${user.fullName || user.email}!`
                  : stats.projects.length === 0
                    ? `Welcome, ${user.fullName || user.email}!`
                    : `Welcome back, ${user.fullName || user.email}!`}
              </Title>
            </Space>
            <Paragraph type="secondary">
              {stats && stats.projects.length === 0
                ? 'Get started by creating your first project.'
                : "Here's what's happening with your API integrations."}
            </Paragraph>
          </Col>
          <Col>
            {stats && stats.availableEnvironments.length > 1 && (
              <Select
                value={selectedEnvironment || stats.environment}
                onChange={handleEnvironmentChange}
                style={{ width: 180 }}
                size="large"
              >
                {stats.availableEnvironments.map((env) => (
                  <Select.Option key={env} value={env}>
                    <Space>
                      {env === 'production' ? (
                        <RocketOutlined style={{ color: '#ff4d4f' }} />
                      ) : (
                        <ExperimentOutlined style={{ color: '#1890ff' }} />
                      )}
                      {env.charAt(0).toUpperCase() + env.slice(1)}
                    </Space>
                  </Select.Option>
                ))}
              </Select>
            )}
            {stats && stats.availableEnvironments.length === 1 && (
              <EnvironmentBadge environmentId={stats.environment as any} />
            )}
          </Col>
        </Row>

        {/* MFA Recommendation Banner */}
        {mfaEnabled === false && !mfaBannerDismissed && (
          <Alert
            message="Secure your account with Two-Factor Authentication"
            description="Add an extra layer of security by enabling MFA."
            type="info"
            showIcon
            icon={<SafetyOutlined />}
            closable
            onClose={dismissMFABanner}
            action={
              <Button type="primary" size="small" onClick={() => router.push('/settings/security')}>
                Enable MFA
              </Button>
            }
          />
        )}

        {/* Alerts */}
        {stats?.alerts && stats.alerts.length > 0 && (
          <Space direction="vertical" style={{ width: '100%' }} size="small">
            {stats.alerts.map((alert, index) => (
              <Alert
                key={index}
                message={alert.message}
                type={alert.alertType}
                showIcon
                action={
                  alert.actionUrl && (
                    <Button size="small" onClick={() => router.push(alert.actionUrl!)}>
                      {alert.actionLabel || 'View'}
                    </Button>
                  )
                }
              />
            ))}
          </Space>
        )}

        {/* Quick Stats - All on one row (4 core + 2 admin when applicable) */}
        <Row gutter={[16, 16]}>
          <Col xs={24} sm={12} md={stats?.pendingTeamInvitations !== null ? 4 : 6}>
            <Card loading={loadingStats} style={{ height: '100%' }}>
              <Statistic
                title={
                  <Tooltip title="Approval requests waiting for a decision">
                    <span>Pending Approvals</span>
                  </Tooltip>
                }
                value={stats?.pendingApprovals ?? 0}
                prefix={<ClockCircleOutlined />}
                valueStyle={{
                  color: (stats?.pendingApprovals ?? 0) > 0 ? '#faad14' : undefined,
                }}
              />
            </Card>
          </Col>
          <Col xs={24} sm={12} md={stats?.pendingTeamInvitations !== null ? 4 : 6}>
            <Card loading={loadingStats} style={{ height: '100%' }}>
              <Statistic
                title={
                  <Tooltip
                    title={
                      isInheritedTz && tzContext.companyTimezone !== 'UTC'
                        ? `Based on company timezone (${tzContext.companyTimezone})`
                        : 'Requests since midnight'
                    }
                  >
                    <span>Requests Today</span>
                  </Tooltip>
                }
                value={stats?.requestsToday ?? 0}
                prefix={<AuditOutlined />}
              />
            </Card>
          </Col>
          <Col xs={24} sm={12} md={stats?.pendingTeamInvitations !== null ? 4 : 6}>
            <Card loading={loadingStats} style={{ height: '100%' }}>
              <Statistic
                title={
                  <Tooltip title="Percentage of requests approved (last 7 days)">
                    <span>Approval Rate (7d)</span>
                  </Tooltip>
                }
                value={stats?.approvalRate7d ?? 0}
                suffix="%"
                prefix={<CheckCircleOutlined />}
                valueStyle={{
                  color: (stats?.approvalRate7d ?? 0) >= 90 ? '#52c41a' : undefined,
                }}
              />
            </Card>
          </Col>
          <Col xs={24} sm={12} md={stats?.pendingTeamInvitations !== null ? 4 : 6}>
            <Card loading={loadingStats} style={{ height: '100%' }}>
              {webhookHealth && (
                <Statistic
                  title="Webhook Health"
                  value={webhookHealth.text}
                  prefix={webhookHealth.icon}
                  valueStyle={{ color: webhookHealth.color }}
                />
              )}
            </Card>
          </Col>
          {/* Admin stats - inline with core metrics */}
          {stats?.pendingTeamInvitations !== null && stats?.pendingTeamInvitations !== undefined && (
            <>
              <Col xs={24} sm={12} md={4}>
                <Card loading={loadingStats} style={{ height: '100%' }}>
                  <Statistic
                    title={
                      <Tooltip title="Team invitations waiting to be accepted">
                        <span>Pending Invites</span>
                      </Tooltip>
                    }
                    value={stats.pendingTeamInvitations}
                    prefix={<TeamOutlined />}
                    valueStyle={{
                      color: stats.pendingTeamInvitations > 0 ? '#1890ff' : undefined,
                    }}
                  />
                </Card>
              </Col>
              <Col xs={24} sm={12} md={4}>
                <Card loading={loadingStats} style={{ height: '100%' }}>
                  <Statistic
                    title={
                      <Tooltip title="Approvers pending verification">
                        <span>Unverified Approvers</span>
                      </Tooltip>
                    }
                    value={stats?.pendingApproverVerifications ?? 0}
                    prefix={<UserAddOutlined />}
                    valueStyle={{
                      color: (stats?.pendingApproverVerifications ?? 0) > 0 ? '#faad14' : undefined,
                    }}
                  />
                </Card>
              </Col>
            </>
          )}
        </Row>

        {/* Onboarding + Suggested Actions */}
        {(() => {
          // Onboarding checklist section
          const showOnboarding = !!stats?.onboarding;
          const onboardingSection = showOnboarding ? (() => {
            const ob = stats.onboarding!;
            const envProjects = stats.projects?.filter(p => p.environmentId === ob.environment) || [];
            const soloProject = envProjects.length === 1 ? envProjects[0].projectId : null;
            const policyLink = soloProject ? `/projects/${soloProject}/policies` : '/projects';
            const testLink = soloProject ? `/projects/${soloProject}/integrations` : '/projects';
            const steps = [
              { done: ob.hasProject, title: 'Create a project', desc: 'Organize your approval workflows', link: '/projects?create=true', icon: <ProjectOutlined /> },
              { done: ob.hasApprover, title: 'Add an approver', desc: 'Set up who can approve requests', link: '/approvers', icon: <UserAddOutlined /> },
              { done: ob.hasPolicy, title: 'Create an approval policy', desc: 'Define approval rules for your project', link: policyLink, icon: <FileProtectOutlined /> },
              { done: ob.hasApiKey, title: 'Generate an API key', desc: 'Authenticate your agent or app', link: '/settings/api-keys', icon: <KeyOutlined /> },
              { done: ob.hasFirstRequest, title: 'Send your first request', desc: 'Test the integration end-to-end', link: testLink, icon: <SendOutlined /> },
            ];
            const completed = steps.filter(s => s.done).length;
            const nextIdx = steps.findIndex(s => !s.done);

            return (
              <Card
                key="onboarding"
                title={<Space align="center"><span>Getting Started</span><Tag color="blue" style={{ margin: 0 }}>{completed}/{steps.length} complete</Tag><EnvironmentBadge environmentId={ob.environment as 'staging' | 'production'} showTooltip={false} /></Space>}
              >
                <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                  <Progress
                    percent={Math.round((completed / steps.length) * 100)}
                    strokeColor="#52c41a"
                    showInfo={false}
                    strokeWidth={8}
                  />
                  <Steps
                    direction="vertical"
                    size="small"
                    current={nextIdx === -1 ? steps.length : nextIdx}
                    items={steps.map((step, i) => ({
                      title: (
                        <span
                          style={{ cursor: 'pointer', color: step.done ? undefined : '#1890ff' }}
                          onClick={() => {
                            if (step.link.startsWith('http')) {
                              window.open(step.link, '_blank');
                            } else {
                              router.push(step.link);
                            }
                          }}
                        >
                          {step.title} {!step.done && <ArrowRightOutlined style={{ fontSize: 12 }} />}
                        </span>
                      ),
                      description: step.desc,
                      status: step.done ? 'finish' : i === nextIdx ? 'process' : 'wait',
                      icon: step.done ? <CheckCircleOutlined style={{ color: '#52c41a' }} /> : step.icon,
                    }))}
                  />
                </Space>
              </Card>
            );
          })() : null;

          // Suggested Actions section
          // When onboarding is visible, skip "create project" (already in checklist)
          const hasPendingActions = (stats?.pendingApprovals ?? 0) > 0;
          const hasTeamActions = (stats?.pendingTeamInvitations ?? 0) > 0;
          const hasApproverActions = (stats?.pendingApproverVerifications ?? 0) > 0;
          const hasWebhookIssues = stats?.webhookHealth === 'error';
          const hasNoProjects = (stats?.projects?.length ?? 0) === 0;

          const showCreateProjectActions = hasNoProjects && !showOnboarding;
          const showActions = hasPendingActions || hasTeamActions || hasApproverActions || hasWebhookIssues || showCreateProjectActions;
          const actionsSection = showActions ? (
            <Card key="actions" title="Suggested Actions">
              <Space wrap size={12}>
                {hasPendingActions && (
                  <Button
                    type="primary"
                    icon={<ClockCircleOutlined />}
                    size="large"
                    onClick={() =>
                      router.push(`/requests?environment=${selectedEnvironment}&status=pending`)
                    }
                  >
                    Review {stats?.pendingApprovals} Pending Approval{(stats?.pendingApprovals ?? 0) > 1 ? 's' : ''}
                  </Button>
                )}

                {hasTeamActions && (
                  <Button
                    icon={<TeamOutlined />}
                    size="large"
                    style={{ minWidth: 180 }}
                    onClick={() => router.push('/team/members?tab=invitations')}
                  >
                    View Team Invitations
                  </Button>
                )}

                {hasApproverActions && (
                  <Button
                    icon={<UserAddOutlined />}
                    size="large"
                    style={{ minWidth: 180 }}
                    onClick={() => router.push('/approvers')}
                  >
                    View Pending Approvers
                  </Button>
                )}

                {hasWebhookIssues && (
                  <Button
                    danger
                    icon={<WarningOutlined />}
                    size="large"
                    onClick={() => router.push('/settings/webhooks')}
                  >
                    Check Webhook Issues
                  </Button>
                )}

                {showCreateProjectActions && (
                  <Button
                    type="primary"
                    icon={<PlusOutlined />}
                    size="large"
                    onClick={() => router.push('/projects?create=true')}
                  >
                    Create First Project
                  </Button>
                )}

              </Space>
            </Card>
          ) : null;

          return <>{onboardingSection}{actionsSection}</>;
        })()}

        {/* Projects Section */}
        <div>
          {/* Section Header */}
          <Row justify="space-between" align="middle" style={{ marginBottom: 16 }}>
            <Col>
              <Space>
                <ProjectOutlined style={{ fontSize: 20 }} />
                <Title level={4} style={{ margin: 0 }}>Projects</Title>
                {stats && (
                  <EnvironmentBadge environmentId={stats.environment as any} />
                )}
              </Space>
            </Col>
            <Col>
              <Button type="link" onClick={() => router.push('/projects')}>
                View All <ArrowRightOutlined />
              </Button>
            </Col>
          </Row>

          {loadingStats ? (
            <Row gutter={[16, 16]}>
              <Col xs={24} sm={12} lg={8}><Card><Skeleton active /></Card></Col>
              <Col xs={24} sm={12} lg={8}><Card><Skeleton active /></Card></Col>
              <Col xs={24} sm={12} lg={8}><Card><Skeleton active /></Card></Col>
            </Row>
          ) : sortedProjects.length > 0 ? (
            <Row gutter={[16, 16]}>
              {sortedProjects.map((project) => {
                const isPinned = preferences?.pinnedProjectIds?.includes(project.projectId);
                return (
                <Col xs={24} sm={12} lg={8} key={project.projectId}>
                  <Card
                    hoverable
                    onClick={() => router.push(`/projects/${project.projectId}`)}
                    style={{
                      height: '100%',
                      ...getProjectStatusStyle(project),
                    }}
                    styles={{
                      body: { padding: '16px 20px' },
                    }}
                  >
                    <Space direction="vertical" size={8} style={{ width: '100%' }}>
                      <div>
                        <Space size={4}>
                          <Text strong style={{ fontSize: 16 }}>
                            {project.projectName}
                          </Text>
                          {isPinned && (
                            <PushpinFilled style={{ color: '#faad14', fontSize: 12 }} />
                          )}
                        </Space>
                        {project.description && (
                          <div>
                            <Text type="secondary" style={{ fontSize: 13 }}>
                              {project.description.length > 50
                                ? `${project.description.slice(0, 50)}...`
                                : project.description}
                            </Text>
                          </div>
                        )}
                      </div>

                      <Row justify="space-between" align="middle">
                        <Col>
                          <Space size="middle">
                            <Tooltip title="Requests today">
                              <Space size={4}>
                                <AuditOutlined style={{ color: '#8c8c8c' }} />
                                <Text strong={project.requestsToday > 0}>
                                  {project.requestsToday}
                                </Text>
                              </Space>
                            </Tooltip>
                            {project.pendingCount > 0 && (
                              <Tooltip title="Pending approvals">
                                <Badge
                                  count={project.pendingCount}
                                  style={{ backgroundColor: '#faad14' }}
                                />
                              </Tooltip>
                            )}
                          </Space>
                        </Col>
                        <Col>
                          <Text type="secondary" style={{ fontSize: 12 }}>
                            {formatRelative(project.lastActivity)}
                          </Text>
                        </Col>
                      </Row>
                    </Space>
                  </Card>
                </Col>
              );
              })}

              {/* Add New Project Card */}
              <Col xs={24} sm={12} lg={8}>
                <Card
                  hoverable
                  onClick={() => router.push('/projects?create=true')}
                  style={{
                    height: '100%',
                    minHeight: 120,
                    border: '2px dashed #d9d9d9',
                    background: '#fafafa',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                  }}
                  styles={{
                    body: {
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      width: '100%',
                    },
                  }}
                >
                  <Space direction="vertical" align="center">
                    <PlusOutlined style={{ fontSize: 24, color: '#1890ff' }} />
                    <Text type="secondary">New Project</Text>
                  </Space>
                </Card>
              </Col>
            </Row>
          ) : (
            /* Empty State — simplified when onboarding checklist is visible above */
            <Card style={{ textAlign: 'center', padding: '48px 24px' }}>
              <Empty
                image={<RocketOutlined style={{ fontSize: 64, color: '#1890ff' }} />}
                description={
                  <Text type="secondary">
                    No projects in {selectedEnvironment || stats?.environment || 'this environment'} yet
                  </Text>
                }
              >
                <Space>
                  <Button
                    type="primary"
                    size="large"
                    icon={<PlusOutlined />}
                    onClick={() => router.push('/projects?create=true')}
                  >
                    Create Project
                  </Button>
                </Space>
              </Empty>
            </Card>
          )}
        </div>

      </Space>
    </div>
  );
}
