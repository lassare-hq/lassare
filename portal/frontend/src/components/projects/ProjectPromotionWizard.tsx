'use client';

/**
 * ProjectPromotionWizard Component
 * Updated: Phase 48 - Simplified webhook handling
 *
 * Multi-step wizard for promoting staging projects to production.
 * Uses the promotion-preview endpoint to get staging approvers
 * and allows mapping them to production equivalents.
 *
 * Steps:
 * 1. Review - Show what will be promoted
 * 2. Map Approvers - Map staging approvers to production (if any)
 * 3. Confirm - Review and confirm promotion
 *
 * Note: Webhook mapping step removed in Phase 48. System approvers must
 * use existing production approvers (which have their own webhooks).
 * Webhooks are no longer mapped separately.
 */

import { useState, useEffect } from 'react';
import {
  Modal,
  Steps,
  Button,
  Space,
  Typography,
  Alert,
  Descriptions,
  Spin,
  Tag,
  Divider,
  Result,
  Checkbox,
} from 'antd';
import { App } from 'antd';
import {
  RocketOutlined,
  CheckCircleOutlined,
  ProjectOutlined,
  UserOutlined,
  ExclamationCircleOutlined,
} from '@ant-design/icons';
import ApproverMappingStep, { type ApproverMappingItem } from '@/components/approvers/ApproverMappingStep';
import AddApproverModal from '@/components/approvers/AddApproverModal';
import EnvironmentBadge from '@/components/EnvironmentBadge';
import api from '@/services/api-client';

const { Text, Title, Paragraph } = Typography;

interface PromotionPreviewResponse {
  sourceProjectId: string;
  sourceProjectName: string;
  targetProjectId?: string;
  targetProjectName?: string;
  targetExists: boolean;
  // Linked project info for re-promotion tracking
  linkedProjectId?: string;
  linkedProjectName?: string;
  stagingApprovers: ApproverMappingItem[];
  // Note: Webhook fields kept for API compatibility but not used in wizard
  stagingWebhooks: unknown[];
  globalApprovers: { approverId: string; displayName: string; approverType: string; status: string; environmentId?: string | null }[];
  productionApprovers: { approverId: string; displayName: string; approverType: string; status: string; environmentId?: string | null }[];
  globalWebhooks: unknown[];
  productionWebhooks: unknown[];
  policies: { policyId: string; policyName: string; approvers: string[]; requiresMapping: boolean }[];
  // Orphaned policies (in prod but not in staging - will be deleted on promotion)
  orphanedPolicies: { policyId: string; policyName: string; approvers: string[]; requiresMapping: boolean }[];
  requiresMapping: boolean;
  canPromote: boolean;
  validationIssues: { field: string; message: string; severity: string }[];
}

interface ProjectPromotionWizardProps {
  projectId: string;
  projectName: string;
  open: boolean;
  onCancel: () => void;
  onSuccess: (productionProjectId: string) => void;
}

export default function ProjectPromotionWizard({
  projectId,
  projectName,
  open,
  onCancel,
  onSuccess,
}: ProjectPromotionWizardProps) {
  const { message } = App.useApp();
  const [currentStep, setCurrentStep] = useState(0);
  const [loading, setLoading] = useState(true);
  const [promoting, setPromoting] = useState(false);
  const [preview, setPreview] = useState<PromotionPreviewResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Promotion completion state
  const [promotionComplete, setPromotionComplete] = useState(false);
  const [productionProjectId, setProductionProjectId] = useState<string>('');

  // Add Approver Modal state
  const [showAddApproverModal, setShowAddApproverModal] = useState(false);
  const [createApproverForStaging, setCreateApproverForStaging] = useState<string | null>(null);

  // Mapping states (webhooks removed in Phase 48 - handled via system approver mapping)
  const [approverMappings, setApproverMappings] = useState<Record<string, { action: string; targetId?: string }>>({});

  // Policy deletion confirmation state
  const [confirmPolicyDeletion, setConfirmPolicyDeletion] = useState(false);

  // Fetch promotion preview when modal opens
  useEffect(() => {
    if (open && projectId) {
      fetchPromotionPreview();
    }
  }, [open, projectId]);

  // Reset state when modal closes
  useEffect(() => {
    if (!open) {
      setCurrentStep(0);
      setPreview(null);
      setError(null);
      setApproverMappings({});
      setPromotionComplete(false);
      setProductionProjectId('');
      setConfirmPolicyDeletion(false);  // Reset confirmation
    }
  }, [open]);

  const fetchPromotionPreview = async (): Promise<PromotionPreviewResponse | null> => {
    setLoading(true);
    setError(null);
    try {
      const response = await api.post<PromotionPreviewResponse>(`/projects/${projectId}/promotion-preview`, {});
      setPreview(response.data);

      // Initialize default mappings
      // If already linked to production resource, default to "use existing"
      // Otherwise NO default - force user to make explicit choice
      const defaultApproverMappings: Record<string, { action: string; targetId?: string }> = {};
      response.data.stagingApprovers.forEach(a => {
        if (a.productionApproverId) {
          // Already linked from previous promotion - default to use existing
          defaultApproverMappings[a.stagingApproverId] = {
            action: 'use_existing',
            targetId: a.productionApproverId
          };
        } else {
          // Not linked - no default, user must choose
          defaultApproverMappings[a.stagingApproverId] = { action: '' };
        }
      });
      setApproverMappings(defaultApproverMappings);
      console.log('🔥 [Wizard] Initial approver mappings:', defaultApproverMappings);

      // Note: Webhook mappings removed in Phase 48
      // System approvers must use existing production approvers (which have their own webhooks)
      return response.data;
    } catch (err: any) {
      setError(err.response?.data?.detail || err.message || 'Failed to load promotion preview');
      return null;
    } finally {
      setLoading(false);
    }
  };

  const handlePromote = async () => {
    if (!preview) return;

    console.log('🔥 [Wizard] Starting promotion with mappings:', approverMappings);

    setPromoting(true);
    try {
      // Build request body with mappings
      const approverMappingsList = Object.entries(approverMappings).map(([stagingId, mapping]) => {
        const stagingApprover = preview.stagingApprovers.find(a => a.stagingApproverId === stagingId);
        return {
          stagingApproverId: stagingId,
          stagingApproverName: stagingApprover?.stagingApproverName || '',
          stagingApproverType: stagingApprover?.stagingApproverType || 'person',
          stagingEnvironment: stagingApprover?.stagingEnvironment,
          action: mapping.action,
          productionApproverId: mapping.targetId || null,
        };
      });

      console.log('🔥 [Wizard] Built approver mappings list:', approverMappingsList);

      // Note: Webhook mappings removed in Phase 48
      // System approvers must use existing production approvers (which have their own webhooks)
      const requestPayload = {
        approverMappings: approverMappingsList,
        webhookMappings: [], // Empty - webhooks handled via system approver mapping
        confirmPolicyDeletion,  // Include confirmation for orphaned policy deletion
      };

      console.log('🔥 [Wizard] Sending promotion request:', JSON.stringify(requestPayload, null, 2));

      const response = await api.post(`/projects/${projectId}/promote`, requestPayload);

      console.log('🔥 [Wizard] Promotion response:', response.data);

      if (response.data.validationResult?.success === false) {
        message.error('Promotion failed due to validation errors');
        setError('Promotion failed. Please check the validation issues and try again.');
      } else {
        // Set completion state and move to completion screen
        setProductionProjectId(response.data.projectId);
        setPromotionComplete(true);
        setCurrentStep((prev) => prev + 1);
      }
    } catch (err: any) {
      const errorMessage = err.response?.data?.detail || err.message || 'Promotion failed';
      message.error(errorMessage);
      setError(errorMessage);
    } finally {
      setPromoting(false);
    }
  };

  const handleNext = () => {
    setCurrentStep((prev) => prev + 1);
  };

  const handlePrevious = () => {
    setCurrentStep((prev) => prev - 1);
  };

  const handleNewApproverCreated = async (newApproverId?: string) => {
    // Store the staging ID before closing modal
    const stagingId = createApproverForStaging;
    console.log('🔥 [Wizard] New approver created, stagingId:', stagingId, 'newApproverId:', newApproverId);

    // Close modal
    setShowAddApproverModal(false);
    setCreateApproverForStaging(null);

    // Save current mappings before refresh
    const currentMappings = { ...approverMappings };
    console.log('🔥 [Wizard] Saved current mappings before refresh:', currentMappings);

    // Refresh the promotion preview to get the newly created approver
    const updatedPreview = await fetchPromotionPreview();
    console.log('🔥 [Wizard] Preview refreshed, production approvers:', updatedPreview?.productionApprovers?.length);

    // Restore previous mappings (fetchPromotionPreview resets them)
    setApproverMappings(currentMappings);
    console.log('🔥 [Wizard] Restored previous mappings:', currentMappings);

    // Auto-set the targetId for this staging approver using the ID from AddApproverModal
    if (stagingId && newApproverId) {
      // Find the approver details for display
      const newApprover = updatedPreview?.productionApprovers?.find(a => a.approverId === newApproverId);

      console.log('🔥 [Wizard] Setting new approver mapping:', {
        stagingId,
        action: 'create_new',
        targetId: newApproverId,
        targetName: newApprover?.displayName || 'Unknown',
      });

      setApproverMappings(prev => ({
        ...prev,
        [stagingId]: {
          action: 'create_new',
          targetId: newApproverId,
        },
      }));

      message.success(`New approver "${newApprover?.displayName || newApproverId}" configured successfully!`);
    } else if (stagingId && !newApproverId) {
      console.error('🔥 [Wizard] ERROR: newApproverId is missing! Cannot set mapping.');
      message.error('Failed to configure new approver - ID missing');
    }
  };

  // Check if approver mappings are complete
  const approverMappingsComplete = Object.entries(approverMappings).every(([id, mapping]) => {
    // Must have an action selected
    if (!mapping.action || mapping.action === '') {
      console.log('🔥 [Wizard] Validation failed for', id, '- no action selected');
      return false;
    }
    // If "use_existing" or "create_new", must have configured/selected a target
    if (mapping.action === 'use_existing' || mapping.action === 'create_new') {
      const hasTarget = !!mapping.targetId;
      if (!hasTarget) {
        console.log('🔥 [Wizard] Validation failed for', id, '- action:', mapping.action, 'but no targetId');
      }
      return hasTarget;
    }
    return true;
  });

  // Note: Webhook mappings removed in Phase 48 - handled via system approver mapping

  // Build dynamic steps based on what needs to be mapped
  const buildSteps = () => {
    const steps = [
      { title: 'Review', icon: <ProjectOutlined /> },
    ];

    if (preview?.stagingApprovers && preview.stagingApprovers.length > 0) {
      steps.push({ title: 'Approvers', icon: <UserOutlined /> });
    }

    // Note: Webhook step removed in Phase 48

    steps.push({ title: 'Confirm', icon: <CheckCircleOutlined /> });

    return steps;
  };

  const steps = buildSteps();

  // Map UI step to content step
  const getContentStep = (uiStep: number) => {
    // If promotion is complete, show completion screen
    if (promotionComplete) return 'complete';

    if (uiStep === 0) return 'review';

    const hasApprovers = preview?.stagingApprovers && preview.stagingApprovers.length > 0;

    if (uiStep === 1 && hasApprovers) return 'approvers';

    return 'confirm';
  };

  const renderStepContent = () => {
    if (loading) {
      return (
        <div style={{ textAlign: 'center', padding: 48 }}>
          <Spin size="large" />
          <div style={{ marginTop: 16 }}>
            <Text type="secondary">Loading promotion preview...</Text>
          </div>
        </div>
      );
    }

    if (error && !preview) {
      return (
        <Result
          status="error"
          title="Failed to Load Preview"
          subTitle={error}
          extra={
            <Button onClick={fetchPromotionPreview}>Try Again</Button>
          }
        />
      );
    }

    if (!preview) return null;

    const contentStep = getContentStep(currentStep);

    switch (contentStep) {
      case 'review':
        return (
          <div>
            <Alert
              message="Promotion Overview"
              description={
                preview.targetExists ? (
                  <Space direction="vertical" size={0}>
                    <Text>This will update the existing production project:</Text>
                    <Text strong>{preview.targetProjectName}</Text>
                    <Text type="secondary" code style={{ fontSize: 12 }}>{preview.targetProjectId}</Text>
                  </Space>
                ) : (
                  `This will create a new production project named "${preview.sourceProjectName}".`
                )
              }
              type="info"
              showIcon
              style={{ marginBottom: 24 }}
            />

            <Descriptions bordered column={1} size="small" title="Source Project (Staging)">
              <Descriptions.Item label="Name">{preview.sourceProjectName}</Descriptions.Item>
              <Descriptions.Item label="ID">
                <Text code>{preview.sourceProjectId}</Text>
              </Descriptions.Item>
              <Descriptions.Item label="Environment">
                <EnvironmentBadge environmentId="staging" />
              </Descriptions.Item>
              <Descriptions.Item label="Policies">
                {preview.policies.length === 0 ? (
                  <Text type="secondary">No policies configured</Text>
                ) : (
                  <Space wrap>
                    {preview.policies.map(p => (
                      <Tag key={p.policyId} color={p.requiresMapping ? 'orange' : 'green'}>
                        {p.policyName}
                        {p.requiresMapping && ' (needs mapping)'}
                      </Tag>
                    ))}
                  </Space>
                )}
              </Descriptions.Item>
            </Descriptions>

            <Divider />

            <Title level={5}>Resources to Map</Title>
            <Space direction="vertical" style={{ width: '100%' }}>
              <div>
                <Text strong>Staging Approvers: </Text>
                <Tag>{preview.stagingApprovers.length}</Tag>
                {preview.stagingApprovers.length === 0 && (
                  <Text type="secondary" style={{ marginLeft: 8 }}>
                    (No staging-scoped approvers)
                  </Text>
                )}
              </div>
              {/* Note: Staging Webhooks display removed in Phase 48 */}
              <div>
                <Text strong>Global Approvers: </Text>
                <Tag color="green">{preview.globalApprovers.length}</Tag>
                <Text type="secondary" style={{ marginLeft: 8 }}>
                  (Available in all environments - no mapping needed)
                </Text>
              </div>
            </Space>

            {preview.validationIssues.length > 0 && (
              <>
                <Divider />
                <Alert
                  message="Validation Warnings"
                  description={
                    <ul style={{ marginBottom: 0, paddingLeft: 20 }}>
                      {preview.validationIssues.map((issue, idx) => (
                        <li key={idx}>
                          <Text type={issue.severity === 'error' ? 'danger' : 'warning'}>
                            {issue.message}
                          </Text>
                        </li>
                      ))}
                    </ul>
                  }
                  type="warning"
                  showIcon
                />
              </>
            )}

            {/* Orphaned policies warning */}
            {preview.orphanedPolicies && preview.orphanedPolicies.length > 0 && (
              <>
                <Divider />
                <Alert
                  message="Policies to be Removed"
                  description={
                    <Space direction="vertical" style={{ width: '100%' }}>
                      <Text>
                        The following {preview.orphanedPolicies.length} polic{preview.orphanedPolicies.length === 1 ? 'y' : 'ies'} exist in production but not in staging.
                        {preview.orphanedPolicies.length === 1 ? ' It' : ' They'} will be removed during promotion:
                      </Text>
                      <Space wrap>
                        {preview.orphanedPolicies.map(p => (
                          <Tag key={p.policyId} color="red">{p.policyName}</Tag>
                        ))}
                      </Space>
                      <Checkbox
                        checked={confirmPolicyDeletion}
                        onChange={(e) => setConfirmPolicyDeletion(e.target.checked)}
                      >
                        I understand that {preview.orphanedPolicies.length} polic{preview.orphanedPolicies.length === 1 ? 'y' : 'ies'} will be removed from production
                      </Checkbox>
                    </Space>
                  }
                  type="error"
                  showIcon
                  icon={<ExclamationCircleOutlined />}
                />
              </>
            )}
          </div>
        );

      case 'approvers':
        return (
          <ApproverMappingStep
            stagingApprovers={preview.stagingApprovers}
            productionApprovers={preview.productionApprovers}
            globalApprovers={preview.globalApprovers}
            mappings={approverMappings}
            onMappingsChange={(newMappings) => {
              console.log('🔥 [Wizard] Approver mappings changed by user:', newMappings);
              setApproverMappings(newMappings);
            }}
            isComplete={approverMappingsComplete}
            onCreateNewClick={(stagingId) => {
              setCreateApproverForStaging(stagingId);
              setShowAddApproverModal(true);
            }}
          />
        );

      // Note: 'webhooks' case removed in Phase 48 - handled via system approver mapping

      case 'confirm':
        return (
          <div>
            <Alert
              message="Confirm Production Approvers"
              description="Review the approvers that will be configured in production. This is your last chance to verify before promoting."
              type="warning"
              showIcon
              icon={<ExclamationCircleOutlined />}
              style={{ marginBottom: 24 }}
            />

            <Space direction="vertical" style={{ width: '100%' }} size="large">
              {/* Project Summary */}
              <Descriptions bordered column={1} size="small" title="Project">
                <Descriptions.Item label="Source">
                  <Space>
                    {preview.sourceProjectName}
                    <EnvironmentBadge environmentId="staging" />
                  </Space>
                </Descriptions.Item>
                <Descriptions.Item label="Target">
                  <Space>
                    {preview.targetExists ? preview.targetProjectName : preview.sourceProjectName}
                    <EnvironmentBadge environmentId="production" />
                    {preview.targetExists ? (
                      <Tag color="orange">UPDATE</Tag>
                    ) : (
                      <Tag color="green">NEW</Tag>
                    )}
                  </Space>
                </Descriptions.Item>
              </Descriptions>

              {/* Approvers Detail */}
              {Object.keys(approverMappings).length > 0 && (
                <>
                  <Descriptions bordered column={1} size="small" title="Approvers">
                    {Object.entries(approverMappings).map(([stagingId, mapping]) => {
                      const stagingApprover = preview.stagingApprovers.find(a => a.stagingApproverId === stagingId);
                      if (!stagingApprover) return null;

                      let actionText = '';
                      let actionColor: 'green' | 'blue' | 'orange' = 'green';
                      let details = stagingApprover.stagingApproverName;

                      if (mapping.action === 'use_existing') {
                        const prodApprover = [...preview.productionApprovers, ...preview.globalApprovers]
                          .find(a => a.approverId === mapping.targetId);
                        actionText = 'Use Existing';
                        actionColor = 'blue';
                        details = prodApprover?.displayName || mapping.targetId || '';
                      } else if (mapping.action === 'make_global') {
                        // Check if approver is already global
                        const isAlreadyGlobal = stagingApprover.stagingEnvironment === null;
                        actionText = isAlreadyGlobal ? 'Use Global' : 'Make Global';
                        actionColor = 'green';
                        details = isAlreadyGlobal
                          ? `${stagingApprover.stagingApproverName} (already available in all environments)`
                          : `${stagingApprover.stagingApproverName} (will be available in all environments)`;
                      } else if (mapping.action === 'create_new') {
                        actionText = 'Create New';
                        actionColor = 'orange';
                        // If user configured a specific production approver (via AddApproverModal), show its name
                        if (mapping.targetId) {
                          const configuredApprover = [...preview.productionApprovers, ...preview.globalApprovers]
                            .find(a => a.approverId === mapping.targetId);
                          details = configuredApprover?.displayName || mapping.targetId;
                        } else {
                          details = `Copy of ${stagingApprover.stagingApproverName}`;
                        }
                      }

                      return (
                        <Descriptions.Item
                          key={stagingId}
                          label={
                            <Space>
                              <Tag color={actionColor}>{actionText}</Tag>
                              <Text type="secondary">{stagingApprover.stagingApproverName}</Text>
                            </Space>
                          }
                        >
                          {details}
                        </Descriptions.Item>
                      );
                    })}
                  </Descriptions>
                  {(() => {
                    const makingGlobal = Object.entries(approverMappings)
                      .filter(([stagingId, mapping]) => {
                        const stagingApprover = preview.stagingApprovers.find(a => a.stagingApproverId === stagingId);
                        return mapping.action === 'make_global' && stagingApprover?.stagingEnvironment !== null;
                      });
                    const usingGlobal = Object.entries(approverMappings)
                      .filter(([stagingId, mapping]) => {
                        const stagingApprover = preview.stagingApprovers.find(a => a.stagingApproverId === stagingId);
                        return mapping.action === 'make_global' && stagingApprover?.stagingEnvironment === null;
                      });

                    return (
                      <>
                        {makingGlobal.length > 0 && (
                          <Alert
                            message="Make Global Warning"
                            description="You are making one or more approvers global. This will make them available in BOTH staging and production environments. Ensure these are the correct contacts for production use."
                            type="warning"
                            showIcon
                            icon={<ExclamationCircleOutlined />}
                          />
                        )}
                        {usingGlobal.length > 0 && (
                          <Alert
                            message="Using Global Approvers"
                            description="You are using global approvers that are already available in all environments. No changes will be made to their environment scope."
                            type="info"
                            showIcon
                          />
                        )}
                      </>
                    );
                  })()}
                </>
              )}

              {/* Note: Webhooks Detail section removed in Phase 48 */}

              {/* Policies Summary */}
              <Descriptions bordered column={1} size="small" title="Policies">
                <Descriptions.Item label="Policies to Copy">
                  {preview.policies.length === 0 ? (
                    <Text type="secondary">No policies configured</Text>
                  ) : (
                    <Space wrap>
                      {preview.policies.map(p => (
                        <Tag key={p.policyId}>{p.policyName}</Tag>
                      ))}
                    </Space>
                  )}
                </Descriptions.Item>
                {/* Show orphaned policies to be removed */}
                {preview.orphanedPolicies && preview.orphanedPolicies.length > 0 && (
                  <Descriptions.Item label="Policies to Remove">
                    <Space wrap>
                      {preview.orphanedPolicies.map(p => (
                        <Tag key={p.policyId} color="red">{p.policyName}</Tag>
                      ))}
                    </Space>
                  </Descriptions.Item>
                )}
              </Descriptions>

              {/* Reminder about policy deletion confirmation */}
              {preview.orphanedPolicies && preview.orphanedPolicies.length > 0 && (
                <Alert
                  message={`${preview.orphanedPolicies.length} polic${preview.orphanedPolicies.length === 1 ? 'y' : 'ies'} will be removed from production`}
                  type="warning"
                  showIcon
                  icon={<ExclamationCircleOutlined />}
                />
              )}

              {error && (
                <Alert
                  message="Promotion Error"
                  description={error}
                  type="error"
                  showIcon
                />
              )}
            </Space>
          </div>
        );

      case 'complete':
        return (
          <Result
            status="success"
            title="Promotion Complete!"
            subTitle={
              <Space direction="vertical" size="small">
                <Text>Your project has been successfully promoted to production.</Text>
                <Text type="secondary">
                  Production Project ID: <Text code>{productionProjectId}</Text>
                </Text>
              </Space>
            }
            extra={[
              <Descriptions key="summary" bordered column={1} size="small" style={{ marginTop: 16, textAlign: 'left' }}>
                <Descriptions.Item label="Created Approvers">
                  {Object.values(approverMappings).filter(m => m.action === 'create_new').length}
                </Descriptions.Item>
                <Descriptions.Item label="Linked Approvers">
                  {Object.values(approverMappings).filter(m => m.action === 'use_existing').length}
                </Descriptions.Item>
                <Descriptions.Item label="Global Approvers">
                  {Object.values(approverMappings).filter(m => m.action === 'make_global').length}
                </Descriptions.Item>
                {/* Note: Webhooks Configured removed in Phase 48 */}
                <Descriptions.Item label="Policies Copied">
                  {preview?.policies.length || 0}
                </Descriptions.Item>
              </Descriptions>,
              Object.values(approverMappings).filter(m => m.action === 'create_new').length > 0 && (
                <Alert
                  key="warning"
                  message="Next Steps"
                  description="Remember to update webhook URLs and verify production configuration before sending live traffic."
                  type="warning"
                  showIcon
                  style={{ marginTop: 16, textAlign: 'left' }}
                />
              ),
            ]}
          />
        );

      default:
        return null;
    }
  };

  // Determine if Next button should be disabled
  const isNextDisabled = () => {
    if (!preview) return true;

    const contentStep = getContentStep(currentStep);

    if (contentStep === 'approvers' && !approverMappingsComplete) {
      return true;
    }

    // Note: webhooks check removed in Phase 48

    return false;
  };

  return (
    <Modal
      title={
        <Space>
          <RocketOutlined />
          Promote Project to Production
        </Space>
      }
      open={open}
      onCancel={onCancel}
      width={800}
      destroyOnClose
      footer={
        promotionComplete
          ? [
              <Button key="close" onClick={onCancel}>
                Close
              </Button>,
              <Button
                key="view"
                type="primary"
                onClick={() => onSuccess(productionProjectId)}
              >
                View Production Project
              </Button>,
            ]
          : [
              <Button key="cancel" onClick={onCancel} disabled={promoting}>
                Cancel
              </Button>,
              currentStep > 0 && (
                <Button key="previous" onClick={handlePrevious} disabled={promoting || loading}>
                  Previous
                </Button>
              ),
              currentStep < steps.length - 1 ? (
                <Button
                  key="next"
                  type="primary"
                  onClick={handleNext}
                  disabled={isNextDisabled() || loading}
                >
                  Next
                </Button>
              ) : (
                <Button
                  key="promote"
                  type="primary"
                  icon={<RocketOutlined />}
                  onClick={handlePromote}
                  loading={promoting}
                  disabled={
                    loading ||
                    !preview?.canPromote ||
                    // Block if orphaned policies exist but not confirmed
                    (preview?.orphanedPolicies?.length > 0 && !confirmPolicyDeletion)
                  }
                >
                  Promote to Production
                </Button>
              ),
            ]
      }
    >
      <Steps current={currentStep} items={steps} style={{ marginTop: 24, marginBottom: 24 }} />

      {renderStepContent()}

      {/* Add Approver Modal for creating new production approver */}
      <AddApproverModal
        open={showAddApproverModal}
        onCancel={() => {
          setShowAddApproverModal(false);
          setCreateApproverForStaging(null);
        }}
        onSuccess={handleNewApproverCreated}
        initialEnvironment="production"
        lockedEnvironment="production"
        lockedType={
          createApproverForStaging && preview
            ? preview.stagingApprovers.find(a => a.stagingApproverId === createApproverForStaging)?.stagingApproverType
            : undefined
        }
        autoVerify={true}
      />
    </Modal>
  );
}
