import { TestBed, ComponentFixture } from '@angular/core/testing';
import { NoopAnimationsModule } from '@angular/platform-browser/animations';
import { FormsModule } from '@angular/forms';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { MatToolbarModule } from '@angular/material/toolbar';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatCardModule } from '@angular/material/card';
import { MatInputModule } from '@angular/material/input';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatProgressBarModule } from '@angular/material/progress-bar';
import { MatDividerModule } from '@angular/material/divider';
import { MatSnackBarModule } from '@angular/material/snack-bar';
import { MatTooltipModule } from '@angular/material/tooltip';
import { MatSelectModule } from '@angular/material/select';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { AppComponent } from './app.component';

describe('AppComponent', () => {
  let fixture: ComponentFixture<AppComponent>;
  let component: AppComponent;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      declarations: [AppComponent],
      imports: [
        NoopAnimationsModule, FormsModule, MatToolbarModule, MatButtonModule, MatIconModule, MatCardModule,
        MatInputModule, MatFormFieldModule, MatProgressBarModule, MatDividerModule, MatSnackBarModule,
        MatTooltipModule, MatSelectModule, MatProgressSpinnerModule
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
    expect(el.textContent).not.toContain('How it works');

    component.askSuggested('What are the key points?');
    const req = http.expectOne('/api/sessions/abc/ask');
    req.flush({ answer: 'Points [1]', sources: [{ filename: 'a.pdf', location: 'p. 1', quote: 'q' }] });
    fixture.detectChanges();
    expect(component.messages.length).toBe(2);
    expect(el.textContent).toContain('a.pdf, p. 1');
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
