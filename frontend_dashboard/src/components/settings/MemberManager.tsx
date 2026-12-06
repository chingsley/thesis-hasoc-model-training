import { useCallback, useEffect, useState } from 'react';
import { format, parseISO } from 'date-fns';
import { Loader2, UserMinus, Users } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import { fetchOrganizationMembers, removeOrganizationMember } from '@/lib/api/client';
import { ApiError } from '@/lib/api/http';
import type { MemberInfo } from '@/lib/types';
import { useAuthStore } from '@/lib/store/auth';
import { settingsSectionHeaderClass } from '@/components/settings/settings-form-layout';

function formatJoined(iso: string): string {
  try {
    return format(parseISO(iso), 'MMM d, yyyy');
  } catch {
    return iso.slice(0, 10);
  }
}

function parseApiError(err: unknown): string {
  if (err instanceof ApiError) {
    try {
      const parsed = JSON.parse(err.message) as { detail?: string; };
      if (typeof parsed.detail === 'string') return parsed.detail;
    } catch {
      /* plain text body */
    }
    return err.message || 'Request failed';
  }
  return 'Something went wrong';
}

function roleLabel(member: MemberInfo): string {
  if (member.is_you) return 'You';
  if (member.is_platform_admin) return 'Platform admin';
  return 'Member';
}

/**
 * Members of the active organization, for platform admins. Removing a member signs them out,
 * stops them signing in and revokes their API keys; their posts, flags and relabels stay.
 * Inviting the same email again (Team invites) brings the account back.
 */
export function MemberManager() {
  const user = useAuthStore((s) => s.user);
  const orgName = user?.org_name ?? 'this organization';
  const activeOrgId = user?.organization_id;
  const [members, setMembers] = useState<MemberInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<MemberInfo | null>(null);

  const loadMembers = useCallback(async () => {
    setLoading(true);
    try {
      setMembers(await fetchOrganizationMembers());
      setError(null);
    } catch (err) {
      setError(parseApiError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadMembers();
  }, [loadMembers, activeOrgId]);

  const confirmRemove = async () => {
    if (!pending) return;
    setBusy(true);
    try {
      await removeOrganizationMember(pending.id);
      setPending(null);
      await loadMembers();
    } catch (err) {
      setError(parseApiError(err));
      setPending(null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section
      className="overflow-hidden rounded-xl border border-[var(--hg-border)] bg-white shadow-[var(--hg-shadow)]"
      aria-labelledby="member-manager-title"
    >
      <div className={settingsSectionHeaderClass}>
        <h2
          id="member-manager-title"
          className="font-heading text-base font-semibold text-[var(--hg-ink)]"
        >
          Members
        </h2>
        <p className="mt-1.5 max-w-2xl text-sm text-[var(--hg-muted)]">
          People who can sign in to{' '}
          <span className="font-medium text-[var(--hg-ink)]">{orgName}</span>, the active
          organization. Removing someone signs them out and stops them signing in; the posts,
          flags and relabels they made stay. You can invite them again under Team invites.
        </p>
        {error ? (
          <p className="mt-3 text-sm text-destructive" role="alert">{error}</p>
        ) : null}
      </div>

      {loading ? (
        <div className="flex justify-center py-12">
          <Loader2 className="h-7 w-7 animate-spin text-[var(--hg-subtle)]" />
        </div>
      ) : members.length === 0 ? (
        <div className="px-6 py-10 text-center text-sm text-[var(--hg-muted)]">
          No members in {orgName}.
        </div>
      ) : (
        <div className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead className="w-12 pl-6 normal-case tracking-normal text-xs font-medium" />
                <TableHead className="min-w-[200px] normal-case tracking-normal text-xs font-medium">
                  Email
                </TableHead>
                <TableHead className="normal-case tracking-normal text-xs font-medium">
                  Joined
                </TableHead>
                <TableHead className="normal-case tracking-normal text-xs font-medium">
                  Role
                </TableHead>
                <TableHead className="w-[90px] pr-6 text-right normal-case tracking-normal text-xs font-medium">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {members.map((member) => (
                <TableRow key={member.id} className="hover:bg-[var(--hg-shell)]/40">
                  <TableCell className="pl-6">
                    <span
                      className="flex h-9 w-9 items-center justify-center rounded-lg border border-[var(--hg-border)] bg-[var(--hg-shell)] text-[var(--hg-muted)]"
                      aria-hidden
                    >
                      <Users className="h-4 w-4" />
                    </span>
                  </TableCell>
                  <TableCell>
                    <p className="font-medium text-[var(--hg-ink)]">{member.email}</p>
                    {member.name ? (
                      <p className="text-xs text-[var(--hg-muted)]">{member.name}</p>
                    ) : null}
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-sm text-[var(--hg-muted)]">
                    {formatJoined(member.created_at)}
                  </TableCell>
                  <TableCell className="text-sm text-[var(--hg-muted)]">{roleLabel(member)}</TableCell>
                  <TableCell className="pr-6 text-right">
                    {member.removable ? (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => setPending(member)}
                        className="cursor-pointer text-sm font-medium text-destructive transition-colors hover:text-destructive/80 disabled:opacity-50"
                      >
                        Remove
                      </button>
                    ) : null}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      <Dialog open={pending !== null} onOpenChange={(open) => !open && !busy && setPending(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base font-semibold">
              <UserMinus className="h-4 w-4 text-destructive" aria-hidden />
              Remove {pending?.email}?
            </DialogTitle>
            <DialogDescription className="text-sm leading-relaxed">
              They are removed from {orgName}: they are signed out, can no longer sign in, and
              their API keys stop working. The posts, flags and relabels they made stay. To bring
              them back, invite the same email again.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={() => setPending(null)}>
              Cancel
            </Button>
            <Button type="button" variant="destructive" disabled={busy} onClick={confirmRemove}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <UserMinus className="h-4 w-4" />}
              Remove
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  );
}
