/**
 * Team Overview Page
 *
 * Main team management hub:
 * - Team member list
 * - Role management
 * - Invite new members
 * - Environment access control
 */

'use client';

import React, { useEffect } from 'react';
import { useRouter } from 'next/navigation';

export default function TeamPage(): React.JSX.Element {
  const router = useRouter();

  // Redirect to team/members
  useEffect(() => {
    router.replace('/team/members');
  }, [router]);

  return null;
}
