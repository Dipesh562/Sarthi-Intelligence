document.addEventListener('DOMContentLoaded', () => {
  const searchInput = document.getElementById('search-input');
  const btnAsk = document.getElementById('btn-ask');
  const btnMic = document.getElementById('btn-mic');
  const langSelect = document.getElementById('lang-select');
  const chips = document.querySelectorAll('.chip');

  const loadingIndicator = document.getElementById('loading-indicator');
  const errorCard = document.getElementById('error-card');
  const errorMessage = document.getElementById('error-message');
  const disambiguationCard = document.getElementById('disambiguation-card');
  const disambiguationTitle = document.getElementById('disambiguation-title');
  const candidateList = document.getElementById('candidate-list');

  const resultsContainer = document.getElementById('results-container');
  const summaryText = document.getElementById('summary-text');
  const chartCard = document.getElementById('chart-card');
  const tableHead = document.getElementById('table-head');
  const tableBody = document.getElementById('table-body');
  const tableRowCount = document.getElementById('table-row-count');
  const btnExportCsv = document.getElementById('btn-export-csv');

  const sqlAccordion = document.getElementById('sql-accordion');
  const sqlHeader = document.getElementById('sql-header');
  const sqlBody = document.getElementById('sql-body');
  const sqlCode = document.getElementById('sql-code');
  const latencyBadge = document.getElementById('latency-badge');
  const rowsBadge = document.getElementById('rows-badge');

  let activeChartInstance = null;
  let currentResultData = null;

  // 1. Chip click handling
  chips.forEach(chip => {
    chip.addEventListener('click', () => {
      searchInput.value = chip.getAttribute('data-query');
      submitQuery();
    });
  });

  // 2. Submit on button or enter key
  btnAsk.addEventListener('click', () => submitQuery());
  searchInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      submitQuery();
    }
  });

  // 3. SQL Accordion toggle
  sqlHeader.addEventListener('click', () => {
    const isVisible = sqlBody.style.display === 'block';
    sqlBody.style.display = isVisible ? 'none' : 'block';
    sqlHeader.querySelector('.accordion-chevron').textContent = isVisible ? '▼' : '▲';
  });

  // 4. Voice Input (Web Speech API)
  let recognition = null;
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

  if (SpeechRecognition) {
    recognition = new SpeechRecognition();
    recognition.continuous = false;
    recognition.interimResults = false;

    recognition.onstart = () => {
      btnMic.classList.add('listening');
    };

    recognition.onend = () => {
      btnMic.classList.remove('listening');
    };

    recognition.onerror = (e) => {
      console.warn('Speech recognition error:', e.error);
      btnMic.classList.remove('listening');
    };

    recognition.onresult = (event) => {
      const transcript = event.results[0][0].transcript;
      searchInput.value = transcript;
      submitQuery();
    };

    btnMic.addEventListener('click', () => {
      if (btnMic.classList.contains('listening')) {
        recognition.stop();
      } else {
        const langMap = {
          'mr': 'mr-IN',
          'hi': 'hi-IN',
          'en': 'en-IN'
        };
        recognition.lang = langMap[langSelect.value] || 'hi-IN';
        try {
          recognition.start();
        } catch (err) {
          console.warn('Mic start failed:', err);
        }
      }
    });
  } else {
    btnMic.style.display = 'none';
  }

  // 5. Query Submission
  async function submitQuery(params = {}) {
    const question = searchInput.value.trim();
    if (!question) return;

    // Reset UI
    errorCard.style.display = 'none';
    disambiguationCard.style.display = 'none';
    resultsContainer.style.display = 'none';
    loadingIndicator.style.display = 'block';
    btnAsk.disabled = true;

    const payload = {
      question: question,
      language: langSelect.value,
      ...params
    };

    try {
      const response = await fetch('/api/v1/brain/sql/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });

      const data = await response.json();
      loadingIndicator.style.display = 'none';
      btnAsk.disabled = false;

      if (!response.ok) {
        showError(data.message || 'Error executing query.');
        return;
      }

      // Check for disambiguation
      if (data.status === 'disambiguation_needed') {
        showDisambiguation(data);
        return;
      }

      // Render successful results
      renderResults(data);

    } catch (err) {
      loadingIndicator.style.display = 'none';
      btnAsk.disabled = false;
      showError('Network error or server unavailable. Please try again.');
    }
  }

  // 6. Disambiguation Handler
  function showDisambiguation(data) {
    disambiguationTitle.textContent = data.message || 'Multiple matches found. Select one:';
    candidateList.innerHTML = '';

    data.candidates.forEach(cand => {
      const btn = document.createElement('button');
      btn.className = 'candidate-btn';
      btn.textContent = cand.name;
      btn.addEventListener('click', () => {
        if (data.disambiguation_type === 'product') {
          submitQuery({ product_id: cand.id, product_name: cand.name });
        } else {
          submitQuery({ customer_id: cand.id, customer_name: cand.name });
        }
      });
      candidateList.appendChild(btn);
    });

    disambiguationCard.style.display = 'block';
  }

  // 7. Render Results
  function renderResults(data) {
    currentResultData = data;
    summaryText.textContent = data.summary;

    latencyBadge.textContent = `${data.elapsed_ms}ms`;
    rowsBadge.textContent = `${data.row_count} rows`;
    sqlCode.textContent = data.sql_shown;

    // Render Table
    tableHead.innerHTML = '';
    tableBody.innerHTML = '';
    tableRowCount.textContent = `${data.row_count} row${data.row_count === 1 ? '' : 's'}${data.truncated ? ' (max limit)' : ''}`;

    if (data.columns && data.columns.length > 0) {
      const headerTr = document.createElement('tr');
      data.columns.forEach(col => {
        const th = document.createElement('th');
        th.textContent = col.name.replace(/_/g, ' ').toUpperCase();
        headerTr.appendChild(th);
      });
      tableHead.appendChild(headerTr);

      data.rows.forEach(row => {
        const tr = document.createElement('tr');
        data.columns.forEach(col => {
          const td = document.createElement('td');
          const val = row[col.name];
          if (col.type === 'currency' && val !== null && val !== undefined) {
            td.className = 'badge-currency';
            td.textContent = `₹${val}`;
          } else if (col.type === 'date') {
            td.className = 'badge-date';
            td.textContent = val || '-';
          } else {
            td.textContent = (val !== null && val !== undefined) ? val : '-';
          }
          tr.appendChild(td);
        });
        tableBody.appendChild(tr);
      });
    }

    // Render Chart if Chart.js is available and chart_hint is given
    renderChart(data);

    resultsContainer.style.display = 'block';
  }

  // 8. Chart Rendering
  function renderChart(data) {
    if (!window.Chart || !data.chart_hint || data.chart_hint === 'none' || data.rows.length <= 1) {
      chartCard.style.display = 'none';
      return;
    }

    const canvas = document.getElementById('brain-chart');
    if (!canvas) return;

    if (activeChartInstance) {
      activeChartInstance.destroy();
      activeChartInstance = null;
    }

    const colTypes = {};
    data.columns.forEach(c => { colTypes[c.name] = c.type; });

    const labelCol = data.columns.find(c => c.type === 'date' || c.type === 'text');
    const valCol = data.columns.find(c => c.type === 'currency' || c.type === 'number');

    if (!labelCol || !valCol) {
      chartCard.style.display = 'none';
      return;
    }

    const labels = data.rows.map(r => r[labelCol.name]);
    const values = data.rows.map(r => parseFloat(r[valCol.name]) || 0);

    const isLine = data.chart_hint === 'line';

    activeChartInstance = new Chart(canvas.getContext('2d'), {
      type: isLine ? 'line' : 'bar',
      data: {
        labels: labels,
        datasets: [{
          label: valCol.name.replace(/_/g, ' '),
          data: values,
          borderColor: '#10b981',
          backgroundColor: isLine ? 'rgba(16, 185, 129, 0.15)' : '#10b981',
          fill: isLine,
          tension: 0.3,
          borderRadius: 6
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false }
        },
        scales: {
          x: {
            grid: { color: 'rgba(255, 255, 255, 0.05)' },
            ticks: { color: '#94a3b8' }
          },
          y: {
            grid: { color: 'rgba(255, 255, 255, 0.05)' },
            ticks: { color: '#94a3b8' }
          }
        }
      }
    });

    chartCard.style.display = 'block';
  }

  // 9. CSV Export
  btnExportCsv.addEventListener('click', () => {
    if (!currentResultData || !currentResultData.rows.length) return;

    const cols = currentResultData.columns.map(c => c.name);
    let csvContent = "data:text/csv;charset=utf-8," + cols.join(",") + "\n";

    currentResultData.rows.forEach(r => {
      const rowStr = cols.map(c => {
        let val = r[c] !== null && r[c] !== undefined ? String(r[c]) : "";
        if (val.includes(",") || val.includes("\"") || val.includes("\n")) {
          val = `"${val.replace(/"/g, '""')}"`;
        }
        return val;
      }).join(",");
      csvContent += rowStr + "\n";
    });

    const encodedUri = encodeURI(csvContent);
    const link = document.createElement("a");
    link.setAttribute("href", encodedUri);
    link.setAttribute("download", `brain_query_${new Date().toISOString().slice(0,10)}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  });

  function showError(msg) {
    errorMessage.textContent = msg;
    errorCard.style.display = 'block';
  }
});
