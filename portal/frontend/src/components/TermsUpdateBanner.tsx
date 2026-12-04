/**
 * Terms Update Banner Component
 *
 * Displays a banner when user's accepted legal document versions are outdated.
 * Shows a modal to review and accept updated documents.
 * Only shows the specific documents that have changed.
 */

'use client';

import React, { useState, useMemo } from 'react';
import { Alert, Button, Modal, Checkbox, Typography, Space } from 'antd';
import { ExclamationCircleOutlined } from '@ant-design/icons';
import { App } from 'antd';
import { api } from '../services/api-client';
import { useAuth, User } from '../contexts/AuthContext';
import { LEGAL_URLS } from '../lib/constants';

const { Text, Link, Paragraph } = Typography;

interface TermsUpdateBannerProps {
  /** Callback when terms are accepted */
  onAccepted?: () => void;
}

export function TermsUpdateBanner({ onAccepted }: TermsUpdateBannerProps): React.JSX.Element | null {
  const { user, refreshUser } = useAuth();
  const { message } = App.useApp();

  const [isModalVisible, setIsModalVisible] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [hasAccepted, setHasAccepted] = useState(false);

  // Check which documents need to be updated
  const { needsUpdate, termsOutdated, privacyOutdated, dpaOutdated } = useMemo(() => {
    if (!user) {
      return { needsUpdate: false, termsOutdated: false, privacyOutdated: false, dpaOutdated: false };
    }

    const currentTermsVersion = user.currentTermsVersion;
    const currentPrivacyVersion = user.currentPrivacyVersion;
    const currentDpaVersion = user.currentDpaVersion;

    if (!currentTermsVersion || !currentPrivacyVersion || !currentDpaVersion) {
      // Config not available - don't block
      return { needsUpdate: false, termsOutdated: false, privacyOutdated: false, dpaOutdated: false };
    }

    const termsOutdated = user.termsVersion !== currentTermsVersion;
    const privacyOutdated = user.privacyVersion !== currentPrivacyVersion;
    const dpaOutdated = user.dpaVersion !== currentDpaVersion;

    return {
      needsUpdate: termsOutdated || privacyOutdated || dpaOutdated,
      termsOutdated,
      privacyOutdated,
      dpaOutdated,
    };
  }, [user]);

  // Build dynamic text based on what changed
  const { bannerTitle, bannerDescription, modalTitle, modalDescription, checkboxText } = useMemo(() => {
    const docs: string[] = [];
    if (termsOutdated) docs.push('Terms of Service');
    if (privacyOutdated) docs.push('Privacy Policy');
    if (dpaOutdated) docs.push('Data Processing Agreement');

    // Join with commas and "and" for the last item
    let docList: string;
    if (docs.length === 1) {
      docList = docs[0];
    } else if (docs.length === 2) {
      docList = docs.join(' and ');
    } else {
      docList = docs.slice(0, -1).join(', ') + ', and ' + docs[docs.length - 1];
    }

    const hasPlural = docs.length > 1;
    const verb = hasPlural ? 'have' : 'has';

    return {
      bannerTitle: `${docList} Updated`,
      bannerDescription: `Our ${docList} ${verb} been updated. Please review and accept to continue using Lassare.`,
      modalTitle: `Legal Document${hasPlural ? 's' : ''} Update`,
      modalDescription: `We have updated our ${docList}. Please review the document${hasPlural ? 's' : ''} below before continuing:`,
      checkboxText: `I have read and agree to the updated ${docList}`,
    };
  }, [termsOutdated, privacyOutdated, dpaOutdated]);

  // Handle accept terms
  const handleAccept = async () => {
    if (!user || !hasAccepted) return;

    const currentTermsVersion = user.currentTermsVersion;
    const currentPrivacyVersion = user.currentPrivacyVersion;
    const currentDpaVersion = user.currentDpaVersion;

    if (!currentTermsVersion || !currentPrivacyVersion || !currentDpaVersion) {
      message.error('Legal document version information not available');
      return;
    }

    setIsLoading(true);
    try {
      await api.post('/users/me/accept-terms', {
        termsVersion: currentTermsVersion,
        privacyVersion: currentPrivacyVersion,
        dpaVersion: currentDpaVersion,
      });

      message.success('Legal documents accepted');
      setIsModalVisible(false);
      setHasAccepted(false);

      // Refresh user to update terms fields
      await refreshUser();
      onAccepted?.();
    } catch (error) {
      console.error('Failed to accept terms:', error);
      message.error('Failed to accept. Please try again.');
    } finally {
      setIsLoading(false);
    }
  };

  // Don't render if no update needed
  if (!needsUpdate || !user) {
    return null;
  }

  return (
    <>
      <Alert
        type="warning"
        showIcon
        icon={<ExclamationCircleOutlined />}
        message={bannerTitle}
        description={
          <Space direction="vertical" size="small">
            <Text>{bannerDescription}</Text>
            <Button type="primary" size="small" onClick={() => setIsModalVisible(true)} style={{ marginTop: 4 }}>
              Review and Accept
            </Button>
          </Space>
        }
        style={{ marginBottom: 16 }}
      />

      <Modal
        title={modalTitle}
        open={isModalVisible}
        onCancel={() => setIsModalVisible(false)}
        footer={[
          <Button key="cancel" onClick={() => setIsModalVisible(false)}>
            Cancel
          </Button>,
          <Button
            key="accept"
            type="primary"
            loading={isLoading}
            disabled={!hasAccepted}
            onClick={handleAccept}
          >
            Accept and Continue
          </Button>,
        ]}
        width={600}
      >
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <Paragraph>{modalDescription}</Paragraph>

          <Space direction="vertical" size="small">
            {termsOutdated && (
              <Link href={LEGAL_URLS.terms} target="_blank" rel="noopener noreferrer">
                Terms of Service (v{user.currentTermsVersion})
              </Link>
            )}
            {privacyOutdated && (
              <Link href={LEGAL_URLS.privacy} target="_blank" rel="noopener noreferrer">
                Privacy Policy (v{user.currentPrivacyVersion})
              </Link>
            )}
            {dpaOutdated && (
              <Link href={LEGAL_URLS.dpa} target="_blank" rel="noopener noreferrer">
                Data Processing Agreement (v{user.currentDpaVersion})
              </Link>
            )}
          </Space>

          <Checkbox
            checked={hasAccepted}
            onChange={(e) => setHasAccepted(e.target.checked)}
          >
            {checkboxText}
          </Checkbox>
        </Space>
      </Modal>
    </>
  );
}

export default TermsUpdateBanner;
