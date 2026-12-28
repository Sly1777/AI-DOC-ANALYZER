import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';

export interface DocumentStat {
  filename: string;
  units: number; // PDF pages or Excel sheets (1 for Word/RTF)
  words: number;
}

export interface SessionResult {
  sessionId: string;
  filenames: string[];
  documents: DocumentStat[];
  chunkCount: number;
  summary: string;
  takeaways: string[];
}

export interface Source {
  filename: string;
  location: string;
  quote: string;
}

export interface Answer {
  answer: string;
  sources: Source[];
}

export interface Summary {
  summary: string;
  takeaways: string[];
}

@Injectable({
  providedIn: 'root'
})
export class DocumentService {
  // Relative URL: `ng serve` proxies it to the backend (proxy.conf.json); in production the backend serves the site.
  readonly apiUrl = '/api';

  constructor(private http: HttpClient) { }

  /** Uploads every file in one request; the backend indexes them and returns the summary. */
  createSession(files: File[], tone: string = 'executive'): Observable<SessionResult> {
    const formData = new FormData();
    files.forEach(file => formData.append('files', file));
    formData.append('tone', tone);
    return this.http.post<SessionResult>(`${this.apiUrl}/sessions`, formData);
  }

  ask(sessionId: string, question: string): Observable<Answer> {
    return this.http.post<Answer>(`${this.apiUrl}/sessions/${sessionId}/ask`, { question });
  }

  summarize(sessionId: string, tone: string = 'executive'): Observable<Summary> {
    return this.http.post<Summary>(`${this.apiUrl}/sessions/${sessionId}/summarize`, { tone });
  }

  deleteSession(sessionId: string): Observable<void> {
    return this.http.delete<void>(`${this.apiUrl}/sessions/${sessionId}`);
  }
}
