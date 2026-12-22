// Antworten der echten API für Postfächer und Antworten (mail-contract.json, erzeugt von
// tests/test_mail_ui_contract.py). Die Zuweisungen prüfen beim Typecheck, dass jedes Pflichtfeld der
// Typen in api.ts in der Antwort vorkommt.
import type { JobDetail, Mailbox, MailboxOptions, MailboxTest, ModelInfo, ReplyDraft, ReplyOptions, UseCase } from "../api";
import contract from "./mail-contract.json";

type RequiredKeys<T> = { [K in keyof T]-?: object extends Pick<T, K> ? never : K }[keyof T];
type HasKeys<T> = { [K in RequiredKeys<T>]: unknown };
const typed = <T,>(value: HasKeys<T>): T => structuredClone(value) as unknown as T;
const list = <T,>(value: HasKeys<T>[]): T[] => structuredClone(value) as unknown as T[];

export const mailFx = {
  mailboxes: () => list<Mailbox>(contract["GET /mailboxes"]),
  options: () => typed<MailboxOptions>(contract["GET /mailboxes/options"]),
  models: () => list<ModelInfo>(contract["GET /models"]),
  useCases: () => list<UseCase>(contract["GET /usecases"]),
  useCase: () => typed<UseCase>(contract["GET /usecases/{id}"]),
  testOk: () => typed<MailboxTest>(contract["POST /mailboxes/{id}/test"]),
  testFailed: () => typed<MailboxTest>(contract["POST /mailboxes/{id}/test (Fehler)"]),
  job: () => typed<JobDetail>(contract["GET /jobs/{id}"]),
  replyOptions: () => typed<ReplyOptions>(contract["GET /jobs/{id}/reply"]),
  replyDraft: () => typed<ReplyDraft>(contract["POST /jobs/{id}/reply/draft"]),
  saved: () => structuredClone(contract["POST /jobs/{id}/reply/save-draft"]),
  sent: () => structuredClone(contract["POST /jobs/{id}/reply/send"]),
};

/** Antwortmöglichkeiten, wie das Backend sie je Modus liefert (siehe replies.capabilities) */
export function optionsFor(mode: Mailbox["access_mode"]): ReplyOptions {
  const options = mailFx.replyOptions();
  options.mailbox = { ...options.mailbox!, access_mode: mode };
  options.can_save_draft = mode !== "read_only";
  options.can_send = mode === "send_with_approval";
  options.reason = mode === "read_only" ? "Das Postfach ist nur lesend verbunden" : null;
  return options;
}
