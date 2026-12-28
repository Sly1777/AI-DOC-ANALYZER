import { Component, ElementRef, OnInit, ViewChild } from '@angular/core';
import { Analysis, DocumentService, Source } from './document.service';

export interface ChatMessage {
  role: 'user' | 'assistant';
  text: string;
  sources?: Source[];
  pending?: boolean;
}

const MAX_FILE_BYTES = 4 * 1024 * 1024;

@Component({
    selector: 'app-root',
    templateUrl: './app.component.html',
    styleUrls: ['./app.component.css'],
    standalone: false
})
export class AppComponent implements OnInit {
  selectedFiles: File[] = [];
  isDragging = false;
  analyzing = false;
  result: Analysis | null = null;

  MAX_DOCS = 5;

  question = '';
  asking = false;
  messages: ChatMessage[] = [];
  expandedSource: Source | null = null;

  notice = '';
  private noticeTimer?: ReturnType<typeof setTimeout>;

  selectedTone = 'executive';
  tones = [
    { value: 'executive', label: 'Brief' },
    { value: 'detailed', label: 'Detailed' },
    { value: 'simplified', label: 'Simple' }
  ];

  readonly year = new Date().getFullYear();
  darkMode = false;

  steps = [
    { title: 'Upload', text: 'Add up to 5 PDF, Word, Excel or RTF files.' },
    { title: 'Summarize', text: 'Read a summary of everything, plus the key takeaways.' },
    { title: 'Ask', text: 'Ask questions and open the passage behind each answer.' }
  ];

  features = [
    { title: 'Answers you can check', text: 'Each answer links to the file, the page or sheet, and the quoted passage.' },
    { title: 'Room for long documents', text: 'Up to about 100,000 words, summarized in parts so nothing is skipped.' },
    { title: 'An honest "not found"', text: 'If the answer is not in your documents, it says so instead of guessing.' },
    { title: 'Reports to share', text: 'Save the summary as PDF or text, and download the whole chat.' }
  ];

  suggestedQuestions = [
    'What are the key points?',
    'What deadlines or dates are mentioned?',
    'Who is mentioned, and in what role?',
    'What numbers or amounts are mentioned?'
  ];

  @ViewChild('chatLog') chatLog?: ElementRef<HTMLElement>;

  constructor(private documentService: DocumentService) { }

  ngOnInit() {
    try {
      const saved = localStorage.getItem('theme');
      this.darkMode = saved ? saved === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
    } catch { /* storage can be unavailable */ }
    this.applyTheme();
  }

  notify(message: string, duration = 4000) {
    clearTimeout(this.noticeTimer);
    this.notice = message;
    this.noticeTimer = setTimeout(() => this.notice = '', duration);
  }

  scrollTo(id: string) {
    if (id === 'top') {
      window.scrollTo({ top: 0, behavior: 'smooth' });
      return;
    }
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  toggleTheme() {
    this.darkMode = !this.darkMode;
    try {
      localStorage.setItem('theme', this.darkMode ? 'dark' : 'light');
    } catch { /* storage can be unavailable */ }
    this.applyTheme();
  }

  private applyTheme() {
    document.body.classList.toggle('dark', this.darkMode);
  }

  handleDragOver(event: DragEvent) {
    event.preventDefault();
    this.isDragging = true;
  }

  handleDragLeave(event: DragEvent) {
    event.preventDefault();
    this.isDragging = false;
  }

  handleDrop(event: DragEvent) {
    event.preventDefault();
    this.isDragging = false;
    this.addFiles(event.dataTransfer?.files);
  }

  onFileSelected(event: Event) {
    const target = event.target as HTMLInputElement;
    this.addFiles(target.files);
    target.value = '';
  }

  private addFiles(fileList: FileList | null | undefined) {
    if (this.analyzing || !fileList) return;
    const files = Array.from(fileList);
    const before = this.selectedFiles.length;

    if (before + files.length > this.MAX_DOCS) {
      this.notify(`You can add up to ${this.MAX_DOCS} files. Some were left out.`, 6000);
    }

    for (const file of files) {
      if (this.selectedFiles.length >= this.MAX_DOCS) break;

      if (this.checkFile(file) && !this.selectedFiles.some(f => f.name === file.name && f.size === file.size)) {
        this.selectedFiles.push(file);
      }
    }
    // Keep the current analysis if every new file was rejected or a duplicate.
    if (this.selectedFiles.length > before) this.resetResult();
  }

  removeFile(index: number) {
    this.selectedFiles.splice(index, 1);
    this.resetResult();
  }

  clearAll() {
    this.selectedFiles = [];
    this.resetResult();
  }

  /** Drops the current analysis when the file set changes. */
  private resetResult() {
    this.result = null;
    this.messages = [];
    this.expandedSource = null;
  }

  private checkFile(file: File): boolean {
    const ext = file.name.split('.').pop()?.toLowerCase() || '';

    if (!['pdf', 'docx', 'rtf', 'xlsx'].includes(ext)) {
      this.notify(`${file.name} can't be used. Choose a PDF, Word (.docx), Excel (.xlsx) or RTF file.`, 6000);
      return false;
    }

    if (file.size > MAX_FILE_BYTES) {
      this.notify(`${file.name} is larger than 4 MB. Try splitting or compressing it.`, 6000);
      return false;
    }

    return true;
  }

  private errorMessage(err: any, fallback: string): string {
    const detail = err?.error?.detail;
    return typeof detail === 'string' ? detail : fallback;
  }

  analyze() {
    if (this.selectedFiles.length === 0 || this.analyzing) return;

    this.analyzing = true;
    this.documentService.analyze(this.selectedFiles, this.selectedTone).subscribe({
      next: (res) => {
        this.resetResult();
        this.result = res;
        this.analyzing = false;
      },
      error: (err) => {
        this.analyzing = false;
        this.notify(this.errorMessage(err, "Your documents couldn't be analyzed. Please try again."), 8000);
      }
    });
  }

  summarize() {
    if (!this.result || this.analyzing) return;
    this.analyzing = true;
    this.documentService.summarize(this.result.chunks, this.selectedTone).subscribe({
      next: (res) => {
        if (this.result) this.result = { ...this.result, ...res };
        this.analyzing = false;
        this.notify('Summary rewritten');
      },
      error: (err) => {
        this.analyzing = false;
        this.notify(this.errorMessage(err, "The summary couldn't be rewritten. Please try again."), 8000);
      }
    });
  }

  askSuggested(question: string) {
    this.question = question;
    this.askQuestion();
  }

  askQuestion() {
    const question = this.question.trim();
    if (!question || !this.result || this.asking) return;

    this.messages.push({ role: 'user', text: question });
    const reply: ChatMessage = { role: 'assistant', text: '', pending: true };
    this.messages.push(reply);
    this.question = '';
    this.asking = true;
    this.scrollChat();

    this.documentService.ask(this.result.chunks, this.result.summary, question).subscribe({
      next: (res) => {
        reply.text = res.answer;
        reply.sources = res.sources;
        reply.pending = false;
        this.asking = false;
        this.scrollChat();
      },
      error: (err) => {
        reply.text = this.errorMessage(err, 'Something went wrong. Please try again.');
        reply.pending = false;
        this.asking = false;
      }
    });
  }

  clearChat() {
    this.messages = [];
    this.expandedSource = null;
  }

  copy(text: string) {
    navigator.clipboard.writeText(text).then(
      () => this.notify('Copied'),
      () => this.notify("Copying isn't allowed in this browser. Select the text and copy it instead.", 6000)
    );
  }

  downloadChat() {
    const lines = this.messages
      .filter(m => !m.pending)
      .map(m => {
        if (m.role === 'user') return `Q: ${m.text}`;
        const sources = (m.sources ?? []).map(s => `  - ${this.sourceLabel(s)}: "${s.quote}"`).join('\n');
        return `A: ${m.text}` + (sources ? `\n  Sources:\n${sources}` : '');
      });
    this.download(lines.join('\n\n'), `${this.exportName}_chat.txt`);
  }

  totalWords(): number {
    return (this.result?.documents ?? []).reduce((sum, d) => sum + d.words, 0);
  }

  readingMinutes(): number {
    return Math.max(1, Math.round(this.totalWords() / 230));
  }

  unitLabel(filename: string, units: number): string {
    const isSheet = filename.toLowerCase().endsWith('.xlsx');
    const noun = isSheet ? 'sheet' : 'page';
    return `${units} ${noun}${units === 1 ? '' : 's'}`;
  }

  sourceLabel(source: Source): string {
    return source.location ? `${source.filename}, ${source.location}` : source.filename;
  }

  toggleSource(source: Source) {
    this.expandedSource = this.expandedSource === source ? null : source;
  }

  private scrollChat() {
    setTimeout(() => {
      const el = this.chatLog?.nativeElement;
      if (el) el.scrollTop = el.scrollHeight;
    });
  }

  private get filenames(): string[] {
    return (this.result?.documents ?? []).map(d => d.filename);
  }

  private get exportName(): string {
    return (this.filenames.join('_') || 'analysis').replace(/[^\p{L}\p{N}._-]+/gu, '_').slice(0, 80);
  }

  /** Uses the browser's own "Save as PDF", which can write every alphabet. Print styles hide the rest of the page. */
  exportPDF() {
    const title = document.title;
    document.title = `${this.exportName}_summary`; // browsers suggest this as the file name
    window.print();
    document.title = title;
  }

  exportTXT() {
    if (!this.result) return;
    const content = `SmartDoc AI report\nFiles: ${this.filenames.join(', ')}\n\nSUMMARY\n${this.result.summary}\n\nKEY TAKEAWAYS\n- ${this.result.takeaways.join('\n- ')}`;
    this.download(content, `${this.exportName}_report.txt`);
  }

  private download(content: string, filename: string) {
    const url = URL.createObjectURL(new Blob([content], { type: 'text/plain;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  }
}
