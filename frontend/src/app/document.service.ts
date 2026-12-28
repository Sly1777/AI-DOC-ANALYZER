import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, forkJoin, map, switchMap } from 'rxjs';

export interface DocumentStat {
  filename: string;
  units: number; // PDF pages or Excel sheets (1 for Word/RTF)
  words: number;
}

/** A passage of a document. The browser keeps these; the server stores nothing. */
export interface Chunk {
  filename: string;
  location: string;
  text: string;
}

export interface Summary {
  summary: string;
  takeaways: string[];
}

export interface Analysis extends Summary {
  documents: DocumentStat[];
  chunks: Chunk[];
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

@Injectable({
  providedIn: 'root'
})
export class DocumentService {
  // Relative URL: `ng serve` proxies it to the backend (proxy.conf.json); in production both share a domain.
  readonly apiUrl = '/api';

  constructor(private http: HttpClient) { }

  /** Reads each file in its own request (hosts limit request size), then summarizes them together. */
  analyze(files: File[], tone: string): Observable<Analysis> {
    return forkJoin(files.map(file => this.read(file))).pipe(
      switchMap(parts => {
        const documents = parts.map(p => p.document);
        const chunks = parts.flatMap(p => p.chunks);
        return this.summarize(chunks, tone).pipe(map(summary => ({ documents, chunks, ...summary })));
      })
    );
  }

  summarize(chunks: Chunk[], tone: string): Observable<Summary> {
    return this.http.post<Summary>(`${this.apiUrl}/summarize`, { chunks, tone });
  }

  ask(chunks: Chunk[], summary: string, question: string): Observable<Answer> {
    return this.http.post<Answer>(`${this.apiUrl}/ask`, { chunks, summary, question });
  }

  private read(file: File): Observable<{ document: DocumentStat; chunks: Chunk[] }> {
    const formData = new FormData();
    formData.append('file', file);
    return this.http.post<{ document: DocumentStat; chunks: Chunk[] }>(`${this.apiUrl}/documents`, formData);
  }
}
