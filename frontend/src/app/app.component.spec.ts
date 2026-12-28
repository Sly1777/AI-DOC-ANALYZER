import { TestBed, ComponentFixture } from '@angular/core/testing';
import { NoopAnimationsModule } from '@angular/platform-browser/animations';
import { FormsModule } from '@angular/forms';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { MatIconModule } from '@angular/material/icon';
import { MatSnackBarModule } from '@angular/material/snack-bar';
import { AppComponent } from './app.component';

describe('AppComponent', () => {
  let fixture: ComponentFixture<AppComponent>;
  let component: AppComponent;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      declarations: [AppComponent],
      imports: [
        NoopAnimationsModule, FormsModule, MatIconModule, MatSnackBarModule,
      ],
      providers: [provideHttpClient(), provideHttpClientTesting()]
    });
    fixture = TestBed.createComponent(AppComponent);
    component = fixture.componentInstance;
    http = TestBed.inject(HttpTestingController);
    fixture.detectChanges();
  });

  afterEach(() => document.body.classList.remove('dark'));

  it('shows the how-it-works section before any analysis', () => {
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('How it works');
    expect(text).toContain('never saved to disk');
    expect(text).toContain('sent to an AI provider');
  });

  it('toggles the dark theme', () => {
    component.darkMode = false;
    component.toggleTheme();
    expect(document.body.classList.contains('dark')).toBeTrue();
    component.toggleTheme();
    expect(document.body.classList.contains('dark')).toBeFalse();
  });

  it('shows stats and suggested questions after analysis, and asks a suggestion', () => {
    component.result = {
      sessionId: 'abc', filenames: ['a.pdf'], chunkCount: 3, summary: 'S', takeaways: ['T one is long enough'],
      documents: [{ filename: 'a.pdf', units: 2, words: 460 }]
    };
    fixture.detectChanges();
    const el = fixture.nativeElement as HTMLElement;
    expect(el.textContent).toContain('2 pages');
    expect(el.textContent).toContain('What are the key points?');

    component.askSuggested('What are the key points?');
    const req = http.expectOne('/api/sessions/abc/ask');
    req.flush({ answer: 'Points [1]', sources: [{ filename: 'a.pdf', location: 'p. 1', quote: 'q' }] });
    fixture.detectChanges();
    expect(component.messages.length).toBe(2);
    expect(el.textContent).toContain('a.pdf, p. 1');
  });

  it('keeps the current analysis when a dropped file is rejected', () => {
    component.result = {
      sessionId: 'abc', filenames: ['a.pdf'], chunkCount: 1, summary: 'S', takeaways: [], documents: []
    };
    component.onFileSelected({ target: { files: [new File(['x'], 'virus.exe')], value: '' } } as unknown as Event);
    expect(component.result).not.toBeNull();
    http.expectNone('/api/sessions/abc');
  });

  it('labels sheets and pages correctly and estimates reading time', () => {
    expect(component.unitLabel('b.xlsx', 1)).toBe('1 sheet');
    expect(component.unitLabel('a.pdf', 3)).toBe('3 pages');
    component.result = {
      sessionId: 'x', filenames: ['a'], chunkCount: 1, summary: '', takeaways: [],
      documents: [{ filename: 'a', units: 1, words: 2300 }]
    };
    expect(component.readingMinutes()).toBe(10);
  });
});
