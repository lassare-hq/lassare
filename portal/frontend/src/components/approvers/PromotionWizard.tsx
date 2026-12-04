'use client';

/**
 * PromotionWizard Component
 *
 * Multi-step wizard for promoting staging approvers to production.
 * Steps:
 * 1. Review staging approver configuration
 * 2. Configure production approver ID
 * 3. Confirm and promote
 */

import { useState } from 'react';
import {
  Modal,
  Steps,
  Button,
  Form,
  Input,
  Checkbox,
  Alert,
  Descriptions,
  Space,
  Tag,
  Typography,
  Divider,
} from 'antd';
import { App } from 'antd';
import {
  RocketOutlined,
  CheckCircleOutlined,
  ExperimentOutlined,
  UserOutlined,
  ApiOutlined,
} from '@ant-design/icons';
import { Approver, PromoteApproverRequest, PromoteApproverResponse, getApproverTypeLabel } from '@/types/approver';
import EnvironmentBadge from '@/components/EnvironmentBadge';

const { Text, Title } = Typography;

interface PromotionWizardProps {
  approver: Approver;
  open: boolean;
  onCancel: () => void;
  onSuccess: (response: PromoteApproverResponse) => void;
  onPromote: (approverId: string, request: PromoteApproverRequest) => Promise<PromoteApproverResponse>;
}

export default function PromotionWizard({
  approver,
  open,
  onCancel,
  onSuccess,
  onPromote,
}: PromotionWizardProps) {
  const { message } = App.useApp();
  const [currentStep, setCurrentStep] = useState(0);
  const [loading, setLoading] = useState(false);
  const [productionApproverId, setProductionApproverId] = useState(`${approver.approverId}-prod`);
  const [copyChannels, setCopyChannels] = useState(true);

  const handlePromote = async () => {
    setLoading(true);
    try {
      const response = await onPromote(approver.approverId, {
        productionApproverId,
        copyChannels,
      });
      message.success(response.message);
      onSuccess(response);
    } catch (error: unknown) {
      const errorMessage = error instanceof Error ? error.message : 'Promotion failed';
      message.error(errorMessage);
    } finally {
      setLoading(false);
    }
  };

  const handleNext = () => {
    setCurrentStep((prev) => prev + 1);
  };

  const handlePrevious = () => {
    setCurrentStep((prev) => prev - 1);
  };

  const steps = [
    {
      title: 'Review',
      icon: <ExperimentOutlined />,
    },
    {
      title: 'Configure',
      icon: <RocketOutlined />,
    },
    {
      title: 'Confirm',
      icon: <CheckCircleOutlined />,
    },
  ];

  const renderStepContent = () => {
    switch (currentStep) {
      case 0:
        return (
          <div>
            <Alert
              message="Promotion Overview"
              description="This wizard will create a production copy of your staging approver. The original staging approver will remain unchanged."
              type="info"
              showIcon
              style={{ marginBottom: 24 }}
            />

            <Title level={5}>Staging Approver Details</Title>
            <Descriptions bordered column={1} size="small">
              <Descriptions.Item label="ID">{approver.approverId}</Descriptions.Item>
              <Descriptions.Item label="Name">{approver.displayName}</Descriptions.Item>
              <Descriptions.Item label="Type">
                <Tag icon={approver.approverType === 'person' ? <UserOutlined /> : <ApiOutlined />}>
                  {getApproverTypeLabel(approver.approverType)}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="Environment">
                <EnvironmentBadge environmentId={approver.environmentId} />
              </Descriptions.Item>
              <Descriptions.Item label="Status">
                <Tag color="green">{approver.status}</Tag>
              </Descriptions.Item>
              {approver.approverType === 'person' && approver.channels.length > 0 && (
                <Descriptions.Item label="Channels">
                  {approver.channels.map((ch, idx) => (
                    <Tag key={idx}>{ch.channelId}</Tag>
                  ))}
                </Descriptions.Item>
              )}
              {approver.approverType === 'system' && approver.webhookName && (
                <Descriptions.Item label="Webhook">{approver.webhookName}</Descriptions.Item>
              )}
            </Descriptions>
          </div>
        );

      case 1:
        return (
          <div>
            <Alert
              message="Configure Production Approver"
              description="Set the ID for the new production approver. The display name will be automatically generated."
              type="info"
              showIcon
              style={{ marginBottom: 24 }}
            />

            <Form layout="vertical">
              <Form.Item
                label="Production Approver ID"
                required
                help="Unique identifier for the production approver"
              >
                <Input
                  value={productionApproverId}
                  onChange={(e) => setProductionApproverId(e.target.value)}
                  placeholder={`${approver.approverId}-prod`}
                  prefix={<RocketOutlined />}
                />
              </Form.Item>

              <Form.Item label="Generated Display Name">
                <Input value={`${approver.displayName} (Production)`} disabled />
              </Form.Item>

              <Divider />

              {approver.approverType === 'person' && approver.channels.length > 0 && (
                <Form.Item>
                  <Checkbox checked={copyChannels} onChange={(e) => setCopyChannels(e.target.checked)}>
                    Copy channel configuration from staging approver
                  </Checkbox>
                  <div style={{ marginTop: 8, marginLeft: 24 }}>
                    <Text type="secondary">
                      {copyChannels
                        ? 'Channels will be copied. Email channels may require verification if not already verified.'
                        : 'No channels will be configured. You will need to add them manually.'}
                    </Text>
                  </div>
                </Form.Item>
              )}
            </Form>
          </div>
        );

      case 2:
        return (
          <div>
            <Alert
              message="Ready to Promote"
              description="Review the details below and click 'Promote to Production' to complete the process."
              type="success"
              showIcon
              style={{ marginBottom: 24 }}
            />

            <Space direction="vertical" style={{ width: '100%' }} size="large">
              <div>
                <Title level={5}>Source (Staging)</Title>
                <Descriptions bordered column={1} size="small">
                  <Descriptions.Item label="ID">{approver.approverId}</Descriptions.Item>
                  <Descriptions.Item label="Name">{approver.displayName}</Descriptions.Item>
                  <Descriptions.Item label="Environment">
                    <EnvironmentBadge environmentId="staging" />
                  </Descriptions.Item>
                </Descriptions>
              </div>

              <div style={{ textAlign: 'center', padding: '16px 0' }}>
                <RocketOutlined style={{ fontSize: 32, color: '#52c41a' }} />
                <div>
                  <Text type="secondary">Will be promoted to</Text>
                </div>
              </div>

              <div>
                <Title level={5}>Target (Production)</Title>
                <Descriptions bordered column={1} size="small">
                  <Descriptions.Item label="ID">{productionApproverId}</Descriptions.Item>
                  <Descriptions.Item label="Name">{`${approver.displayName} (Production)`}</Descriptions.Item>
                  <Descriptions.Item label="Environment">
                    <EnvironmentBadge environmentId="production" />
                  </Descriptions.Item>
                  <Descriptions.Item label="Channels">
                    {approver.approverType === 'person' && copyChannels
                      ? 'Copied from staging (requires re-verification)'
                      : approver.approverType === 'system'
                        ? 'System approver (no channels)'
                        : 'None (configure manually)'}
                  </Descriptions.Item>
                </Descriptions>
              </div>
            </Space>
          </div>
        );

      default:
        return null;
    }
  };

  return (
    <Modal
      title={
        <Space>
          <RocketOutlined />
          Promote Approver to Production
        </Space>
      }
      open={open}
      onCancel={onCancel}
      width={640}
      footer={[
        <Button key="cancel" onClick={onCancel} disabled={loading}>
          Cancel
        </Button>,
        currentStep > 0 && (
          <Button key="previous" onClick={handlePrevious} disabled={loading}>
            Previous
          </Button>
        ),
        currentStep < steps.length - 1 ? (
          <Button key="next" type="primary" onClick={handleNext}>
            Next
          </Button>
        ) : (
          <Button
            key="promote"
            type="primary"
            icon={<RocketOutlined />}
            onClick={handlePromote}
            loading={loading}
          >
            Promote to Production
          </Button>
        ),
      ]}
    >
      <Steps current={currentStep} items={steps} style={{ marginBottom: 24 }} />

      {renderStepContent()}
    </Modal>
  );
}
