/**
 * Payload Template Editor Component
 *
 * JSON editor with syntax highlighting, validation, and live preview.
 *
 * Features:
 * - Monaco editor or CodeMirror for JSON editing
 * - Syntax highlighting and validation
 * - Variable autocomplete: {{request_id}}, {{description}}, etc.
 * - Live preview panel showing rendered output with sample data
 */

'use client';

import React, { useState, useEffect } from 'react';
import {
  Card,
  Space,
  Typography,
  Alert,
  Tabs,
  Tag,
  Divider,
  Row,
  Col,
  Button,
} from 'antd';
import {
  CodeOutlined,
  EyeOutlined,
  InfoCircleOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import { Input } from 'antd';

const { Text, Title } = Typography;
const { TextArea } = Input;

interface PayloadTemplateEditorProps {
  value?: string;
  onChange?: (value: string) => void;
}

// Available template variables
const TEMPLATE_VARIABLES = [
  { name: '{{request_id}}', description: 'Unique request identifier', example: 'req_abc123' },
  { name: '{{title}}', description: 'Request title', example: 'Production Deployment' },
  { name: '{{description}}', description: 'Request description', example: 'Deploy to production' },
  { name: '{{urgency}}', description: 'Urgency level (critical, standard, extended)', example: 'standard' },
  { name: '{{requester}}', description: 'Agent ID or company ID (use metadata for display names)', example: 'agent_xyz' },
  { name: '{{environment}}', description: 'Target environment', example: 'production' },
  { name: '{{created_at}}', description: 'Request creation timestamp', example: '2024-01-15T10:30:00Z' },
  { name: '{{expires_at}}', description: 'Request expiration timestamp', example: '2024-01-15T12:30:00Z' },
  { name: '{{project_id}}', description: 'Project identifier (internal ID)', example: 'proj_xyz789' },
  { name: '{{project_name}}', description: 'Human-readable project name', example: 'My App Production' },
  { name: '{{company_id}}', description: 'Company identifier', example: 'comp_abc123' },
  { name: '{{webhook_id}}', description: 'Webhook identifier', example: 'webhook_abc123' },
  { name: '{{agent_id}}', description: 'Agent identifier', example: 'agent_xyz' },
  { name: '{{metadata.*}}', description: 'Custom metadata from contextPayload', example: '{{metadata.ticket_id}}' },
];

// Sample data for preview
const SAMPLE_DATA: Record<string, string> = {
  request_id: 'req_sample_123abc',
  title: 'Production Deployment Request',
  description: 'Deploy new feature to production environment',
  urgency: 'standard',
  requester: 'agent_sample_xyz',
  environment: 'production',
  created_at: '2024-01-15T10:30:00Z',
  expires_at: '2024-01-15T12:30:00Z',
  project_id: 'proj_sample_xyz',
  project_name: 'My Application',
  company_id: 'comp_sample_abc',
  webhook_id: 'webhook_sample_abc',
  agent_id: 'agent_sample_xyz',
  'metadata.*': 'sample_value',
};

// Default template with example
const DEFAULT_TEMPLATE = `{
  "request_id": "{{request_id}}",
  "description": "{{description}}",
  "requester": "{{requester}}",
  "created_at": "{{created_at}}",
  "environment": "{{environment}}",
  "project_id": "{{project_id}}",
  "company_id": "{{company_id}}"
}`;

// Example payload for ServiceNow
const SERVICENOW_EXAMPLE = `{
  "short_description": "[{{project_name}}] {{title}}",
  "description": "Approval requested for: {{description}}\\n\\nProject: {{project_name}}\\nEnvironment: {{environment}}\\nUrgency: {{urgency}}",
  "urgency": "{{urgency}}",
  "custom_fields": {
    "lassare_request_id": "{{request_id}}",
    "lassare_project_id": "{{project_id}}",
    "environment": "{{environment}}"
  }
}`;

export default function PayloadTemplateEditor({
  value = DEFAULT_TEMPLATE,
  onChange,
}: PayloadTemplateEditorProps): React.JSX.Element {
  const [template, setTemplate] = useState<string>(value);
  const [isValid, setIsValid] = useState<boolean>(true);
  const [validationError, setValidationError] = useState<string>('');
  const [unknownVariables, setUnknownVariables] = useState<string[]>([]);
  const [previewJson, setPreviewJson] = useState<string>('');

  useEffect(() => {
    setTemplate(value);
  }, [value]);

  // Validate and generate preview
  useEffect(() => {
    // Check for unknown variables
    const variablePattern = /\{\{([^}]+)\}\}/g;
    const usedVariables: string[] = [];
    let match;
    while ((match = variablePattern.exec(template)) !== null) {
      usedVariables.push(match[1]);
    }

    // Known variable names (without braces)
    const knownVariableNames = TEMPLATE_VARIABLES.map(v =>
      v.name.replace(/[{}]/g, '')
    );

    // Find unknown variables (metadata.* is special - any metadata.xxx is valid)
    const unknown = usedVariables.filter(v => {
      if (v.startsWith('metadata.')) return false; // metadata.* is always valid
      return !knownVariableNames.includes(v);
    });
    setUnknownVariables(unknown);

    // Validate template is valid JSON structure (ignoring variables)
    try {
      // Replace variables with sample values for validation
      let testTemplate = template;
      TEMPLATE_VARIABLES.forEach(variable => {
        const key = variable.name.replace(/[{}]/g, '');
        const sampleValue = SAMPLE_DATA[key] || 'sample_value';
        // Use replaceAll for simple string replacement
        testTemplate = testTemplate.replaceAll(variable.name, String(sampleValue));
      });
      // Also replace any metadata.* variables
      testTemplate = testTemplate.replace(/\{\{metadata\.[^}]+\}\}/g, 'sample_metadata_value');
      // Replace any remaining unknown variables for JSON validation
      testTemplate = testTemplate.replace(/\{\{[^}]+\}\}/g, 'unknown_variable');

      // Try to parse as JSON
      const parsed = JSON.parse(testTemplate);
      setIsValid(true);
      setValidationError('');

      // Generate pretty preview
      setPreviewJson(JSON.stringify(parsed, null, 2));
    } catch (error: any) {
      setIsValid(false);
      setValidationError(error.message);
      setPreviewJson('');
    }
  }, [template]);

  const handleTemplateChange = (newValue: string) => {
    setTemplate(newValue);
    if (onChange) {
      onChange(newValue);
    }
  };

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      <Card>
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <div>
            <Title level={5}>
              <CodeOutlined /> Payload Template
            </Title>
            <Text type="secondary">
              Customize the JSON payload sent to the webhook URL
            </Text>
          </div>

          <Alert
            message={
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', width: '100%' }}>
                <span>Template Variables</span>
                <Button size="small" type="primary" onClick={() => handleTemplateChange(SERVICENOW_EXAMPLE)}>
                  Load ServiceNow Example
                </Button>
              </div>
            }
            description={
              <Space direction="vertical" size="small" style={{ width: '100%', marginTop: 8 }}>
                <Text>Use double curly braces to insert dynamic values.</Text>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 8 }}>
                  {TEMPLATE_VARIABLES.map((variable) => (
                    <Tag
                      key={variable.name}
                      style={{ cursor: 'pointer' }}
                      onClick={() => {
                        const newTemplate = template + '\n' + variable.name;
                        handleTemplateChange(newTemplate);
                      }}
                    >
                      {variable.name}
                    </Tag>
                  ))}
                </div>
              </Space>
            }
            type="info"
            showIcon
            icon={<InfoCircleOutlined />}
          />

          <Tabs
            defaultActiveKey="editor"
            items={[
              {
                key: 'editor',
                label: (
                  <span>
                    <CodeOutlined /> Template Editor
                  </span>
                ),
                children: (
                  <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                    <TextArea
                      value={template}
                      onChange={(e) => handleTemplateChange(e.target.value)}
                      placeholder="Enter JSON template..."
                      rows={15}
                      style={{
                        fontFamily: 'monospace',
                        fontSize: '13px',
                      }}
                      status={!isValid ? 'error' : ''}
                    />

                    {/* Validation Status */}
                    {!isValid ? (
                      <Alert
                        message="Invalid JSON template"
                        description={validationError}
                        type="error"
                        showIcon
                        icon={<CloseCircleOutlined />}
                      />
                    ) : unknownVariables.length > 0 ? (
                      <Alert
                        message="Unknown variables detected"
                        description={
                          <span>
                            These variables are not supported and will be replaced with empty string:{' '}
                            {unknownVariables.map((v, i) => (
                              <Text key={v} code style={{ marginRight: 4 }}>
                                {`{{${v}}}`}
                              </Text>
                            ))}
                          </span>
                        }
                        type="warning"
                        showIcon
                      />
                    ) : (
                      <Alert
                        message="Valid JSON template"
                        type="success"
                        showIcon
                        icon={<CheckCircleOutlined />}
                      />
                    )}
                  </Space>
                ),
              },
              {
                key: 'preview',
                label: (
                  <span>
                    <EyeOutlined /> Live Preview
                  </span>
                ),
                children: (
                  <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                    <Alert
                      message="Preview with Sample Data"
                      description="This shows how the template will look with actual data"
                      type="info"
                      showIcon
                    />

                    {previewJson ? (
                      <pre
                        style={{
                          background: '#f5f5f5',
                          padding: '16px',
                          borderRadius: '4px',
                          fontFamily: 'monospace',
                          fontSize: '13px',
                          overflow: 'auto',
                          maxHeight: '400px',
                        }}
                      >
                        {previewJson}
                      </pre>
                    ) : (
                      <Alert
                        message="Cannot generate preview"
                        description="Fix validation errors in the template first"
                        type="warning"
                        showIcon
                      />
                    )}
                  </Space>
                ),
              },
              {
                key: 'variables',
                label: (
                  <span>
                    <InfoCircleOutlined /> Available Variables
                  </span>
                ),
                children: (
                  <Space direction="vertical" size="small" style={{ width: '100%' }}>
                    {TEMPLATE_VARIABLES.map((variable) => (
                      <Card key={variable.name} size="small">
                        <Row gutter={16}>
                          <Col span={8}>
                            <Text code strong>
                              {variable.name}
                            </Text>
                          </Col>
                          <Col span={16}>
                            <Space direction="vertical" size={0}>
                              <Text type="secondary">{variable.description}</Text>
                              <Text type="secondary" style={{ fontSize: '12px' }}>
                                Example: <Text code>{variable.example}</Text>
                              </Text>
                            </Space>
                          </Col>
                        </Row>
                      </Card>
                    ))}

                    <Divider />

                    <div>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                        <Text strong>ServiceNow Example Template</Text>
                        <Button size="small" onClick={() => handleTemplateChange(SERVICENOW_EXAMPLE)}>
                          Load This Example
                        </Button>
                      </div>
                      <pre
                        style={{
                          background: '#f5f5f5',
                          padding: '12px',
                          borderRadius: '4px',
                          fontFamily: 'monospace',
                          fontSize: '12px',
                          overflow: 'auto',
                        }}
                      >
                        {SERVICENOW_EXAMPLE}
                      </pre>
                    </div>

                    <Divider />

                    <Alert
                      message="Default Fallback"
                      description="If no custom template is provided, Lassare will send a default payload with all standard fields."
                      type="info"
                      showIcon
                    />
                  </Space>
                ),
              },
            ]}
          />
        </Space>
      </Card>
    </Space>
  );
}
