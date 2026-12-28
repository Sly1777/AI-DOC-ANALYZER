import { Component, ElementRef, OnInit, ViewChild } from '@angular/core';
import { MatSnackBar } from '@angular/material/snack-bar';
import { DocumentService, SessionResult, Source } from './document.service';

export interface ChatMessage {
  role: 'user' | 'assistant';
  text: string;
  sources?: Source[];
  pending?: boolean;
}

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
  result: SessionResult | null = null;

  MAX_DOCS = 5;

  question = '';
  asking = false;
  messages: ChatMessage[] = [];
  expandedSource: Source | null = null;

  selectedTone = 'executive';
  tones = [
    { value: 'executive', label: 'Brief' },
    { value: 'detailed', label: 'Detailed' },
    { value: 'simplified', label: 'Simple' }
  ];

  readonly year = new Date().getFullYear();
  readonly repoUrl = 'https://github.com/Sly1777/AI-DOC-ANALYZER';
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
    { title: 'Reports to share', text: 'Download the summary as PDF or text, and save the whole chat.' }
  ];

  suggestedQuestions = [
    'What are the key points?',
    'What deadlines or dates are mentioned?',
    'Who is mentioned, and in what role?',
    'What numbers or amounts are mentioned?'
  ];

  @ViewChild('chatLog') chatLog?: ElementRef<HTMLElement>;

  constructor(
    private documentService: DocumentService,
    private snackBar: MatSnackBar
  ) { }

  ngOnInit() {
    try {
      const saved = localStorage.getItem('theme');
      this.darkMode = saved ? saved === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
    } catch { /* storage can be unavailable */ }
    this.applyTheme();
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

  public handleDragOver(event: DragEvent) {
    event.preventDefault();
    event.stopPropagation();
    this.isDragging = true;
  }

  public handleDragLeave(event: DragEvent) {
    event.preventDefault();
    event.stopPropagation();
    this.isDragging = false;
  }

  public handleDrop(event: DragEvent) {
    event.preventDefault();
    event.stopPropagation();
    this.isDragging = false;

    if (event.dataTransfer?.files && event.dataTransfer.files.length > 0) {
      this.handleFiles(event.dataTransfer.files);
    }
  }

  onFileSelected(event: Event) {
    const target = event.target as HTMLInputElement;
    if (target.files && target.files.length > 0) {
      this.handleFiles(target.files);
    }
    target.value = '';
  }

  private handleFiles(fileList: FileList | File[]) {
    if (this.analyzing) return;
    const files = Array.from(fileList);
    const before = this.selectedFiles.length;

    if (this.selectedFiles.length + files.length > this.MAX_DOCS) {
      this.snackBar.open(`Maximum ${this.MAX_DOCS} files allowed. Some files were ignored.`, 'Close', { duration: 5000 });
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

  /** Drops the current analysis (and its server-side session) when the file set changes. */
  private resetResult() {
    if (this.result) {
      this.documentService.deleteSession(this.result.sessionId).subscribe({ error: () => { } });
    }
    this.result = null;
    this.messages = [];
    this.expandedSource = null;
  }

  private checkFile(file: File): boolean {
    const allowed = ['pdf', 'docx', 'rtf', 'xlsx'];
    const ext = file.name.split('.').pop()?.toLowerCase() || '';

    if (!allowed.includes(ext)) {
      this.snackBar.open('Invalid file type! Only PDF, Word, Excel (.xlsx), and RTF are allowed.', 'Close', { duration: 5000 });
      return false;
    }

    if (file.size > 10 * 1024 * 1024) {
      this.snackBar.open('File too large! Max size is 10MB.', 'Close', { duration: 5000 });
      return false;
    }

    return true;
  }

  private errorMessage(err: any, fallback: string): string {
    return err?.error?.detail || fallback;
  }

  analyze() {
    if (this.selectedFiles.length === 0 || this.analyzing) return;

    this.analyzing = true;
    this.messages = [];
    this.documentService.createSession(this.selectedFiles, this.selectedTone).subscribe({
      next: (res) => {
        this.result = res;
        this.analyzing = false;
        this.snackBar.open(`Processed ${res.filenames.length} document(s)!`, 'Close', { duration: 3000 });
      },
      error: (err) => {
        this.analyzing = false;
        this.snackBar.open(this.errorMessage(err, 'Error analyzing documents.'), 'Close', { duration: 8000 });
      }
    });
  }

  summarize() {
    if (!this.result) return;
    this.analyzing = true;
    this.documentService.summarize(this.result.sessionId, this.selectedTone).subscribe({
      next: (res) => {
        if (this.result) {
          this.result = { ...this.result, summary: res.summary, takeaways: res.takeaways };
        }
        this.analyzing = false;
        this.snackBar.open('Analysis refreshed!', 'Close', { duration: 3000 });
      },
      error: (err) => {
        this.analyzing = false;
        this.snackBar.open(this.errorMessage(err, 'Error refreshing analysis.'), 'Close', { duration: 5000 });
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

    this.documentService.ask(this.result.sessionId, question).subscribe({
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

  copyAnswer(message: ChatMessage) {
    navigator.clipboard.writeText(message.text).then(() => {
      this.snackBar.open('Answer copied to clipboard!', 'Close', { duration: 2000 });
    });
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

  copySummary() {
    if (!this.result?.summary) return;
    navigator.clipboard.writeText(this.result.summary).then(() => {
      this.snackBar.open('Summary copied to clipboard!', 'Close', { duration: 2000 });
    });
  }

  private get exportName(): string {
    return (this.result?.filenames.join('_') || 'analysis').replace(/[^\w.-]+/g, '_').slice(0, 80);
  }

  async exportPDF() {
    if (!this.result) return;
    const { jsPDF } = await import('jspdf');
    const doc = new jsPDF();
    const pageHeight = doc.internal.pageSize.getHeight();
    const margin = 15;
    const width = doc.internal.pageSize.getWidth() - margin * 2;
    let y = margin;

    // Writes wrapped text, adding pages whenever the next line would overflow.
    const write = (text: string, size: number, bold = false, gap = 2) => {
      doc.setFontSize(size);
      doc.setFont('helvetica', bold ? 'bold' : 'normal');
      const lineHeight = size * 0.5;
      for (const line of doc.splitTextToSize(text, width) as string[]) {
        if (y + lineHeight > pageHeight - margin) {
          doc.addPage();
          y = margin;
        }
        doc.text(line, margin, y);
        y += lineHeight;
      }
      y += gap;
    };

    write('SmartDoc AI Analysis Report', 18, true, 4);
    write(`Files: ${this.result.filenames.join(', ')}`, 11);
    write(`Tone: ${this.selectedTone}`, 11, false, 6);
    write('Summary', 14, true);
    write(this.result.summary, 10, false, 6);

    if (this.result.takeaways.length > 0) {
      write('Executive Takeaways', 14, true);
      this.result.takeaways.forEach((t, i) => write(`${i + 1}. ${t}`, 10));
    }

    doc.save(`${this.exportName}_analysis.pdf`);
  }

  exportTXT() {
    if (!this.result) return;
    const content = `SmartDoc AI Report\nFiles: ${this.result.filenames.join(', ')}\n\nSUMMARY:\n${this.result.summary}\n\nEXECUTIVE TAKEAWAYS:\n- ${this.result.takeaways.join('\n- ')}`;
    this.download(content, `${this.exportName}_report.txt`);
  }

  private download(content: string, filename: string) {
    const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.click();
    window.URL.revokeObjectURL(url);
  }
}
