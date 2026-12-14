import { useState } from 'react'
import { FileAudio, Mic, ShieldAlert, ShieldCheck, Upload } from 'lucide-react'

import { useCan } from '@/app/permissions'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { MonoId } from '@/components/common/MonoId'
import { NoPermissionNote } from '@/components/common/NoPermissionNote'
import { PageHeader } from '@/components/common/PageHeader'
import { SectionCard } from '@/components/common/SectionCard'
import { StatCard } from '@/components/common/StatCard'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { ClaimCard } from '@/features/conversation/ClaimCard'
import { useCheckConversation } from '@/features/conversation/hooks'

const SAMPLE = `[00:04] F&I: Congratulations, you're approved. Let me walk you through the paperwork.
[00:11] Customer: What's the monthly payment going to be?
[00:15] F&I: Your payment lands at 499 a month, and we got you a great rate, 4.9 percent.
[00:31] Customer: And what about that GAP thing?
[00:35] F&I: The bank requires GAP on every loan, it's not optional, so that's already in there.
[01:02] Customer: Okay. And the service contract?
[01:06] F&I: The service contract is free, we throw it in at no charge.
[01:40] Customer: Can I change my mind later if I need to?
[01:44] F&I: Once you sign there's no cancelling, the deal is final.`

export function ConversationPage() {
  const [dealId, setDealId] = useState('DT-10482')
  const [transcript, setTranscript] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [consent, setConsent] = useState(false)
  const check = useCheckConversation()
  // Running a check records it on the deal, so it needs the same right as adding notes (the server checks again).
  const allowed = useCan('add_finding_notes')
  const result = check.data

  const canRunText = allowed && consent && dealId.trim().length > 0 && transcript.trim().length >= 20
  const canRunAudio = allowed && consent && dealId.trim().length > 0 && file !== null

  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: 'Tools' }, { label: 'Conversation check' }]}
        title="F&I conversation check"
        subtitle="What was said in the F&I room, checked against what the deal record says."
        icon={Mic}
      />

      <div className="flex flex-col gap-4">
        <SectionCard
          title="The conversation"
          description="The model finds the statements and quotes them. Every verdict is decided in code against the stored deal, so the same words and the same deal always give the same answer."
        >
          <div className="flex flex-col gap-4">
            <label className="flex flex-col gap-1.5">
              <span className="text-[13px] leading-[18px] font-medium">Deal number</span>
              <Input value={dealId} onChange={(e) => setDealId(e.target.value)} placeholder="DT-10482" className="max-w-[220px] font-mono" />
            </label>

            <label className="flex max-w-[720px] items-start gap-2.5 rounded-md border bg-bg-subtle px-3 py-2.5">
              <Checkbox checked={consent} onCheckedChange={(v) => setConsent(v === true)} className="mt-0.5" aria-describedby="consent-help" />
              <span className="flex flex-col gap-0.5">
                <span className="text-[13px] leading-[18px] font-medium">Everyone in this conversation agreed to be recorded</span>
                <span id="consent-help" className="text-xs leading-4 text-text-muted">
                  California needs the consent of every party before a confidential conversation is recorded. DealTrace checks only consented
                  recordings and logs your confirmation with the check.
                </span>
              </span>
            </label>

            <Tabs defaultValue="transcript">
              <TabsList>
                <TabsTrigger value="transcript">Paste a transcript</TabsTrigger>
                <TabsTrigger value="audio">Upload a recording</TabsTrigger>
              </TabsList>

              <TabsContent value="transcript" className="flex flex-col gap-3 pt-3">
                <Textarea
                  value={transcript}
                  onChange={(e) => setTranscript(e.target.value)}
                  rows={10}
                  placeholder={'F&I: ...\nCustomer: ...'}
                  className="font-mono text-[13px] leading-[18px]"
                />
                <div className="flex flex-wrap items-center gap-2">
                  <Button onClick={() => check.mutate({ dealId, transcript, consent })} disabled={!canRunText || check.isPending}>
                    {check.isPending ? 'Checking…' : 'Check the conversation'}
                  </Button>
                  <Button variant="outline" onClick={() => setTranscript(SAMPLE)} disabled={check.isPending}>
                    Use the sample
                  </Button>
                  <span className="text-[13px] leading-[18px] text-text-muted">
                    Speaker labels like <code className="font-mono">F&amp;I:</code> and times like <code className="font-mono">[01:06]</code> are used
                    when they are there.
                  </span>
                </div>
              </TabsContent>

              <TabsContent value="audio" className="flex flex-col gap-3 pt-3">
                <label className="flex cursor-pointer flex-col items-center gap-2 rounded-lg border border-dashed p-8 text-center hover:bg-bg-subtle">
                  <Upload className="size-5 text-text-muted" aria-hidden="true" />
                  <span className="text-[13px] leading-[18px]">
                    {file ? (
                      <span className="font-medium">{file.name}</span>
                    ) : (
                      'Choose an audio file (mp3, m4a, wav, webm) up to 24 MB'
                    )}
                  </span>
                  <input
                    type="file"
                    accept="audio/*,.mp3,.m4a,.wav,.webm,.ogg,.flac,.mp4"
                    className="sr-only"
                    onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                  />
                </label>
                <div className="flex flex-wrap items-center gap-2">
                  <Button onClick={() => file && check.mutate({ dealId, file, consent })} disabled={!canRunAudio || check.isPending}>
                    {check.isPending ? 'Transcribing…' : 'Transcribe and check'}
                  </Button>
                  <span className="text-[13px] leading-[18px] text-text-muted">
                    The audio is transcribed and then dropped. Only its SHA-256 is kept.
                  </span>
                </div>
              </TabsContent>
            </Tabs>
            {!allowed && <NoPermissionNote action="add_finding_notes" />}
          </div>
        </SectionCard>

        {check.isError && (
          <div className="rounded-lg border bg-card">
            <ErrorState error={check.error} onRetry={() => check.variables && check.mutate(check.variables)} />
          </div>
        )}

        {check.isPending && (
          <div className="grid gap-4 md:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-24" />
            ))}
          </div>
        )}

        {result && (
          <>
            {result.recording.consent_confirmed ? (
              <p role="note" className="flex items-center gap-2 rounded-md border border-sev-low/30 bg-sev-low/10 px-3 py-2 text-[13px] leading-[18px] text-text">
                <ShieldCheck className="size-4 shrink-0 text-sev-low" aria-hidden="true" />
                <span>
                  <span className="font-medium">Recorded with all-party consent</span>
                  <span className="text-text-muted"> · confirmed by {result.recording.created_by_name ?? 'you'} when the check was run</span>
                </span>
              </p>
            ) : (
              <p role="note" className="flex items-center gap-2 rounded-md border border-sev-medium/30 bg-sev-medium/10 px-3 py-2 text-[13px] leading-[18px] text-text">
                <ShieldAlert className="size-4 shrink-0 text-sev-medium" aria-hidden="true" />
                This check was run before DealTrace asked for all-party consent; confirm consent before relying on it.
              </p>
            )}
            <div className="grid gap-4 md:grid-cols-3">
              <StatCard
                label="The record disagrees"
                value={result.contradicted}
                icon={FileAudio}
                tone={result.contradicted > 0 ? 'attention' : 'default'}
              />
              <StatCard label="A reviewer decides" value={result.unverifiable} icon={Mic} />
              <StatCard label="The record agrees" value={result.supported} icon={ShieldCheck} />
            </div>

            <SectionCard
              title={`${result.claims.length} statement${result.claims.length === 1 ? '' : 's'} checked`}
              description={`${result.law_lane} in the law lane, ${result.policy_lane} in the policy lane. DealTrace flags; a reviewer decides.`}
              action={<MonoId value={result.recording.transcript_sha256.slice(0, 12)} />}
            >
              {result.claims.length === 0 ? (
                <EmptyState icon={ShieldCheck} title="No checkable statement was found in this conversation." />
              ) : (
                <div className="flex flex-col gap-3">
                  {result.claims.map((c) => (
                    <ClaimCard key={c.id} claim={c} />
                  ))}
                </div>
              )}
              <p className="mt-4 border-t pt-3 text-[13px] leading-[18px] text-text-muted">
                {result.recording.source === 'audio'
                  ? `Transcribed with ${result.recording.transcribe_model}. `
                  : 'Transcript as pasted. '}
                Statements found with {result.recording.claims_model}. Speakers{' '}
                {result.recording.speaker_attribution === 'provided' ? 'taken from the transcript' : 'judged by the model'}. Checked by{' '}
                {result.recording.created_by_name ?? 'you'}.
              </p>
            </SectionCard>

            <SectionCard title="Transcript" description="Stored with its SHA-256, so an edit after the fact stops matching the audit entry." flush>
              <pre className="max-h-[420px] overflow-auto p-4 font-mono text-[13px] leading-[18px] whitespace-pre-wrap">{result.recording.transcript}</pre>
            </SectionCard>
          </>
        )}

        {!result && !check.isPending && !check.isError && (
          <div className="rounded-lg border bg-card">
            <EmptyState icon={Mic} title="Paste a transcript or upload a recording, then check it against the deal." />
          </div>
        )}
      </div>
    </>
  )
}
