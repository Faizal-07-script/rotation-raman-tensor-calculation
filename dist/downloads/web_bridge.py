"""Browser adapter for the scientific functions in notebook version 5.

The notebook supplies all tensors, rotations, Jones states, amplitudes,
mathematical traces, validation and scientific figures. This adapter validates
JSON inputs, selects displayed channels and returns browser-readable results.
"""

WEB_STATE = dict(run=None, derivation=None, figures=[], comparisons=[], benchmark=None, validation=None)


_notebook_vector_samples = vector_samples


def vector_samples(vector, angles):
    """Keep exact matrices in the derivation and evaluate large radicals numerically."""
    # Measured lattice lengths can produce exact radicals with integer arguments
    # beyond NumPy's fixed-width range when lambdified in the orientation audit.
    matrix = sp.Matrix(vector)
    if any(abs(integer) > 2**63 - 1 for integer in matrix.atoms(sp.Integer)):
        matrix = matrix.evalf(17)
    return _notebook_vector_samples(matrix, angles)


def web_progress(message):
    try:
        from js import pythonProgress
        pythonProgress(str(message))
    except ImportError:
        pass


def web_json(value):
    return json.dumps(serializable(value), ensure_ascii=False, allow_nan=False)


def web_form(cfg):
    """Convert an actual notebook configuration to explicit visible form values."""
    data = copy.deepcopy(cfg)
    data['mode_values'] = {
        name: {str(symbol): dict(magnitude=float(sp.N(sp.Abs(value))),
                                  phase=float(sp.N(sp.arg(value)*180/sp.pi)) if value != 0 else 0)
               for symbol, value in values.items()}
        for name, values in cfg.get('mode_values', {}).items()
    }
    if cfg.get('custom_tensor') is not None:
        data['custom_tensor'] = [[str(complex(sp.N(x))) for x in row]
                                 for row in sp.Matrix(cfg['custom_tensor']).tolist()]
    data['lattice'] = [float(x) for x in cfg.get('lattice', [1,1,1,90,90,90])]
    data['T_manual'] = [[float(x) for x in row] for row in sp.Matrix(cfg.get('T_manual', sp.eye(3))).tolist()]
    if cfg.get('direct_jones'):
        data['direct_jones'] = {key: float(value) for key, value in cfg['direct_jones'].items()}
    data['paper_parameters'] = {
        **default_paper_parameters('CIRCULAR'), 'theta0_deg': 0,
        'analyzer_zero_deg': 0 if cfg['optics'].startswith('CIRCULAR_') else 45,
        **(cfg.get('paper_parameters') or {}),
    }
    return serializable(data)


def web_mode_definition(definition):
    return dict(irrep=definition['irrep'], parameters=[str(s) for s in parameters_for(definition)],
                tensors=[sp.latex(R) for R in definition['partners']],
                partners=len(definition['partners']), components=[tensor_component_label(R) for R in definition['partners']], note=definition.get('note',''))


def web_catalog():
    materials = {}
    for key, material in MATERIALS.items():
        materials[key] = {**material,
            'definitions': {name:web_mode_definition(item) for name,item in definitions_for(key, material['group']).items()},
            'defaults': web_form(general_config(key))}
    groups = {}
    for key, group in POINT_GROUPS.items():
        definitions = definitions_for('GENERAL', key)
        groups[key] = {k:v for k,v in group.items() if k != 'tensors'}
        groups[key]['definitions'] = {name:web_mode_definition(item) for name,item in definitions.items()}
    examples = {
        'SLIDE': ('Slide-frame Ag components (211)', slide_component_config()),
        'QWP_3D': ('3D crystal with QWP optics', physical_start_config()),
        'QWP_2D': ('Original complex 2D optical reference', qwp_source_config()),
        'LINEAR_BP': ('Complex linear BP reference', linear_bp_reference_config()),
        'CIRCULAR_MOS2': ('Circular-channel monolayer MoS2 example', circular_mos2_reference_config()),
        'SI_500': ('Silicon (500), VV startup example', cubic_fig1_config(0,'VV')),
        'SI_530': ('Silicon (530), VV reference frame', cubic_fig1_config(3,'VV')),
    }
    demo = optical_profile_example()
    example_guide = dict(scope=demo['scope'], tensor=sp.latex(demo['tensor']),
        angles=[0,30,45,90], profiles={key:dict(intensity=sp.latex(value['intensity']),
        values=[float(value['intensity'].subs(alpha,deg(angle))) for angle in [0,30,45,90]])
        for key,value in demo['profiles'].items()})
    return dict(version=AUDIT_VERSION, default_example='SI_500', materials=materials, groups=groups, optical_example=example_guide,
        profiles=GENERAL_PROFILES, optical_guide=optical_method_catalog(),
        derivation_references=DERIVATION_REFERENCES,
        home_equation=annotate_equation(r'R_{lab}=T^TR_cT,\qquad \mathcal A=e_s^\dagger R_\perp E_i,\qquad I=|\mathcal A|^2',scope='record'),
        examples={key:dict(label=value[0],config=web_form(value[1])) for key,value in examples.items()},
        surfaces={**SURFACES, **{f'(5{k}0)':((5,k,0),(k,-5,0)) for k in range(6)}},
        style=PLOT_STYLE_STATUS, sources=UPGRADE_SOURCES,
        validation_procedures=checking_procedure_catalog(),validation_source=OPTICAL_REFERENCE_SOURCE,
        parameter_defaults={str(symbol):dict(magnitude=float(sp.Abs(value)),phase=0) for symbol,value in DEFAULT_VALUES.items()})


def web_configuration(data):
    """Accept finite numerical inputs only; never evaluate source from the form."""
    if data.get('tensor_model') == 'QWP_SOURCE_2D':
        cfg = qwp_source_config()
        cfg['source_parameters'] = {key:exact(real_number(data.get('source_parameters',{}).get(key, value), key))
                                    for key,value in cfg['source_parameters'].items()}
    else:
        cfg = general_config(data.get('material','Si'), data.get('optics','CUBIC_VV'))
        group = data.get('point_group', cfg['point_group'])
        definitions = definitions_for(cfg['material'], group)
        modes = data.get('modes', list(definitions))
        if not isinstance(modes, list) or not modes:
            raise ValueError('Select at least one Raman mode.')
        if any(name not in definitions for name in modes):
            raise ValueError('A selected mode does not belong to the current material or point group.')
        values = {}
        for name in modes:
            values[name] = {}
            for symbol in parameters_for(definitions[name]):
                pair = data.get('mode_values',{}).get(name,{}).get(str(symbol))
                if not isinstance(pair,dict):
                    raise ValueError(f'Enter the coefficient size and phase for {name}: {symbol}.')
                values[name][symbol] = complex_parameter(pair.get('magnitude'), pair.get('phase'))
        lattice = data.get('lattice',cfg['lattice'])
        if not isinstance(lattice,list) or len(lattice)!=6:
            raise ValueError('Enter three lattice lengths and three lattice angles.')
        hkl = [circular_integer(v,'Miller index') for v in data.get('hkl',[2,1,1])]
        if len(hkl)!=3:
            raise ValueError('Miller indices require three integers.')
        uvw = data.get('uvw')
        if uvw is not None:
            uvw = [circular_integer(v,'In-plane index') for v in uvw]
            if len(uvw)!=3:raise ValueError('The in-plane direction requires three integers.')
        paper = {**default_paper_parameters('CIRCULAR'), 'theta0_deg':0, 'analyzer_zero_deg':45}
        supplied = data.get('paper_parameters') or {}
        paper['theta0_deg'] = exact(supplied.get('theta0_deg',0))
        paper['analyzer_zero_deg'] = exact(supplied.get('analyzer_zero_deg',45))
        # Rule-only fields are validated only for a selected circular profile.
        # An inactive hidden field cannot block VV, VH, QWP or direct Jones.
        if cfg['optics'].startswith('CIRCULAR_'):
            paper.update({key:supplied[key] for key in paper if key in supplied})
            if paper['s_in'] not in [-1,1]:raise ValueError('Choose a circular basis label of +1 or -1.')
            paper['N'] = circular_integer(paper['N'],'Cyclic order')
            paper['ell_i'] = circular_integer(paper['ell_i'],'Incident orbital charge')
            if not isinstance(paper['m_ph'],list) or not paper['m_ph']:
                raise ValueError('Enter at least one integer phonon charge for the conditional rule check.')
            paper['m_ph'] = [circular_integer(x,'Phonon charge') for x in paper['m_ph']]
            if paper.get('absorption_delta_m') is not None:
                paper['absorption_delta_m'] = circular_integer(paper['absorption_delta_m'],'Absorption charge')
        custom = None
        if group=='CUSTOM':
            raw = data.get('custom_tensor')
            if not isinstance(raw,list) or len(raw)!=3 or any(not isinstance(row,list) or len(row)!=3 for row in raw):
                raise ValueError('The custom tensor requires a 3 by 3 JSON array.')
            custom = sp.Matrix([[parse_complex(x) for x in row] for row in raw])
        direct = data.get('direct_jones') or dict(theta_i_deg=45,beta_i_deg=90,theta_s0_deg=45,beta_s_deg=0)
        direct = {key:exact(direct[key]) for key in ['theta_i_deg','beta_i_deg','theta_s0_deg','beta_s_deg']}
        orientation = data.get('orientation','hkl')
        matrix = sp.eye(3)
        if orientation=='matrix':
            raw = data.get('T_manual')
            if not isinstance(raw,list) or len(raw)!=3 or any(len(row)!=3 for row in raw):
                raise ValueError('A manual frame requires a real 3 by 3 matrix.')
            matrix = sp.Matrix([[exact(x) for x in row] for row in raw])
        cfg.update(point_group=group,modes=modes,mode_values=values,custom_tensor=custom,
            lattice=tuple(exact(x) for x in lattice),hkl=tuple(hkl),uvw=tuple(uvw) if uvw is not None else None,
            orientation=orientation,T_manual=matrix,normal_sign=circular_integer(data.get('normal_sign',-1),'Normal side'),
            azimuth_deg=exact(data.get('azimuth_deg',0)),paper_parameters=paper,direct_jones=direct)
    points = circular_integer(data.get('plot_points',721),'Angular sample count')
    if points not in [361,721,3601]:raise ValueError('Choose a supported angular grid.')
    label = str(data.get('case_label','Raman tensor calculation')).strip()[:180]
    if not label:label='Raman tensor calculation'
    cfg.update(case_label=label,input_note=str(data.get('input_note',''))[:1200],
               plot_points=points,normalize=bool(data.get('normalize',False)),
               cartesian_plots=bool(data.get('cartesian_plots',False)),
               show_geometry=bool(data.get('show_geometry',True)),show_steps=True)
    return cfg


def web_figure_view(name, figure):
    svg=io.StringIO();figure.savefig(svg,format='svg',bbox_inches='tight',transparent=True)
    png=io.BytesIO();figure.savefig(png,format='png',dpi=115,bbox_inches='tight',transparent=False,facecolor='white')
    return dict(name=name,svg=svg.getvalue(),png='data:image/png;base64,'+base64.b64encode(png.getvalue()).decode())


def web_input_review_view(review):
    geometry=review['geometry']
    axes=[]
    if geometry is not None:
        for index,label in enumerate(['X','Y','Z']):
            axes.append(dict(label=label,latex=r'\mathbf '+label+'='+raman_latex(geometry['T'][:,index])))
    return dict(configuration=web_form(review['config']),axes=axes,equations=review['entries'],
                equation_count=review['equation_count'],intensity_calculated=False)


def web_preflight(input_json):
    """Return checked axes, rotated tensors and Jones states without a polar scan."""
    cfg=web_configuration(json.loads(input_json))
    return web_json(web_input_review_view(prepare_input_review(cfg)))


WEB_AG_SUM = 'Ag (xx + yy + zz)'
WEB_AG_COMPONENTS = ('xx', 'yy', 'zz')


def web_ag_sum_step(trace, equation, explanation, source, symbols=()):
    _lab_tex(trace, equation, explanation, source, symbols, analytical='raman_intensity')
    trace.entries[-1]['reference_ids'] = ['PROGRAM_ALGEBRA']


def web_ag_slide_steps(trace, run):
    """Show the supplied closed forms when the active frame and scan match."""
    if run['optical']['kind'] != 'CUBIC_SIGMA':
        return
    reference_frame = build_orientation(COMPONENT_REFERENCE_GEOMETRY)['T']
    if not np.allclose(numeric(run['geometry']['T']), numeric(reference_frame), rtol=0, atol=1e-12):
        return
    data = component_ag_symbolics()
    source = 'Supplied slide: (211) reference frame'
    trace.note('These closed forms use the slide reference: equal lattice lengths, X along [0 1 −1], '
        'Z opposite the (211) normal, and the stated Jones states. Here a, b and c are coefficient magnitudes.')
    eq = []
    for index, (axis, coeff, (inc, det)) in enumerate(zip(WEB_AG_COMPONENTS, data['coefficients'], data['weights'])):
        label = 'I_{A_g('+axis+')}'
        if index == 0:
            factors = (raman_latex(coeff**2 / 36)
                + r'\left['+raman_latex(sp.expand(6*inc))+r'\right]'
                + r'\left['+raman_latex(sp.expand(6*det))+r'\right]')
            equation = label+'='+factors
        else:
            factors = (raman_latex(coeff**2)
                + r'\left['+raman_latex(inc)+r'\right]\\ &\quad{}\times\left['
                + raman_latex(det)+r'\right]')
            equation = r'\begin{aligned}'+label+'&='+factors+r'\end{aligned}'
        web_ag_sum_step(trace, equation,
            'Multiply the incident and detected projection powers for the '+axis+' component.', source)
        eq.append(factors)
    web_ag_sum_step(trace, r'\begin{aligned}I_{A_g}&='+r'\\ &\quad{}+'.join(eq)+r'\end{aligned}',
        'Insert the three component intensities into the sum.', source)

    angles = (alpha, data['theta'], data['beta'], data['beta_prime'])
    terms = sp.Add.make_args(data['expanded_numerator'])
    constant = sum(term for term in terms if not term.has(*angles))
    lines = [raman_latex(constant)]
    for term in terms:
        if term.has(*angles):
            sign = '-' if term.could_extract_minus_sign() else '+'
            lines.append(sign+raman_latex(-term if sign=='-' else term))
    denominator = raman_latex(data['denominator'])
    web_ag_sum_step(trace,
        r'\begin{aligned}I_{A_g}&=\frac{1}{'+denominator+r'}\Bigl['
        +r'\\ &\qquad{}'.join(lines)+r'\Bigr]\end{aligned}',
        'Expand the products and collect the angular terms over a common denominator.', source)
    web_ag_sum_step(trace,
        r'I_{A_g}(\alpha)=\frac{'+raman_latex(data['final_numerator'])+'}{'+denominator+'}',
        'For σ⁺α, set θ = π/4 and β = β′ = π/2 in the expanded expression.', source)


def web_include_ag_sum(run, derivation):
    """Add the slide's sum of the three calculated Cartesian intensities."""
    cfg=run['config']
    if not cfg.get('show_ag_sum'):
        return
    names = [f'Ag({axis})' for axis in WEB_AG_COMPONENTS]
    parts = [run['display_channels'][name] for name in names]
    records = [record for part in parts for record in part['records']]
    values = parts[0]['values']
    summed = evaluate_terms(dict(terms=records), values, run['angles'])
    run['display_channels'][WEB_AG_SUM]=dict(name=WEB_AG_SUM,base_mode='Ag',source_mode='Ag',
        component=None,kind='Ag component intensity sum',optical=parts[0]['optical'],
        records=records,values=values,curve=summed['total'],summary=summed['summary'],
        partner_curves=summed['components'],normalization_group='Ag')
    run['display_curves'][WEB_AG_SUM]=summed['total']
    run['display_summaries'][WEB_AG_SUM]=summed['summary']
    run['presentation_policy']['Ag']='The three component plots and their intensity sum follow the supplied slide convention.'
    run['presentation_policy']['complete_mode']='Complete-mode calculations are kept separately in the audit.'

    for entry in derivation['entries']:
        if entry.get('source_equation')=='Complete coherent Raman mode':
            entry['value']=(r'\begin{aligned}'
                r'I_{A_g(\mu)}&=\left|\hat e_s^*R^{\prime}_{\mu}\hat e_i\right|^2,'
                r'\qquad \mu\in\{xx,yy,zz\}\\[4pt]'
                r'I_{A_g}&=I_{A_g(xx)}+I_{A_g(yy)}+I_{A_g(zz)}'
                r'\end{aligned}')
            entry['explanation']='Square each component amplitude separately, then add the three intensities at the same angle.'
            entry['source_equation']=entry['derivation_note']='Ag component intensity sum (slide convention)'
            entry['reference_ids']=['PROGRAM_ALGEBRA']
            entry['symbols']=[
                dict(id='ag_component_powers',latex=r'I_{A_g(\mu)}',
                    meaning='Intensity calculated from just component μ of the crystal-frame Ag tensor.',units='relative intensity'),
                dict(id='ag_rotated_components',latex=r'R^{\prime}_{\mu}',
                    meaning='Component μ (xx, yy or zz) after rotation to the measurement frame.',units='relative tensor units'),
            ]
            break

    component_finals = [item for item in derivation['finals'] if item['channel'] in names]
    variable = component_finals[0]['variable']
    expression = sp.factor_terms(sum(item['expression'] for item in component_finals))
    plot_expression = display_intensity(summed['summary'], variable)
    plot_equation = 'I_{A_g}('+raman_latex(variable)+')'+r'\approx '+raman_latex(plot_expression)
    trace=CalculationTrace(variable,cfg)
    trace.entries=derivation['entries']
    trace.section_number,trace.operation_number=map(int,trace.entries[-1]['step'].split('.'))
    trace.section('Ag component intensity sum')
    web_ag_slide_steps(trace, run)
    web_ag_sum_step(trace, plot_equation,
        'The Ag sum polar plot uses this intensity at each scan angle after substituting the entered coefficients.',
        'Ag component intensity sum: polar plot')
    mathematics=trace.markdown(False)
    derivation.update(markdown=mathematics,mathematics_markdown=mathematics,
        explained_markdown=trace.markdown(True),symbol_legend=calculation_symbol_legend(trace.entries),
        reference_ids=calculation_reference_ids(trace.entries))
    derivation['finals'].append(dict(channel=WEB_AG_SUM,variable=variable,expression=expression,
        substituted=plot_expression,summary=symbolic_intensity_summary(records),plot_equation=plot_equation))


WEB_BG_MODES = ('B1g', 'B2g', 'B3g')
WEB_BG_SUM = 'B1g + B2g + B3g'


def web_include_bg_sum(run, derivation=None):
    """Add the intensities of three distinct D2h modes at each scan angle."""
    cfg = run['config']
    if not cfg.get('show_bg_sum'):
        return
    parts = [run['display_channels'][name] for name in WEB_BG_MODES]
    records = [record for part in parts for record in part['records']]
    values = {symbol: value for part in parts for symbol, value in part['values'].items()}
    summed = evaluate_terms(dict(terms=records), values, run['angles'])
    run['display_channels'][WEB_BG_SUM] = dict(
        name=WEB_BG_SUM, base_mode=WEB_BG_SUM, source_mode=None, component=None,
        kind='Sum of three distinct mode intensities', optical=parts[0]['optical'],
        records=records, values=values, curve=summed['total'], summary=summed['summary'],
        partner_curves=summed['components'], normalization_group=WEB_BG_SUM)
    run['display_curves'][WEB_BG_SUM] = summed['total']
    run['display_summaries'][WEB_BG_SUM] = summed['summary']
    run['presentation_policy']['Bg sum'] = 'Add the three raw mode intensities at each angle before any display normalization.'
    if derivation is None:
        return

    finals = {item['channel']: item for item in derivation['finals']}
    variable = finals[WEB_BG_MODES[0]]['variable']
    expression = sp.factor_terms(sum(finals[name]['expression'] for name in WEB_BG_MODES))
    plot_expression = display_intensity(summed['summary'], variable)
    plot_equation = r'I_{\mathrm{sum}}(' + raman_latex(variable) + r')\approx ' + raman_latex(plot_expression)
    trace = CalculationTrace(variable, cfg)
    trace.entries = derivation['entries']
    trace.section_number = max(int(entry['step'].split('.')[0]) for entry in trace.entries if 'step' in entry)
    trace.section('B1g + B2g + B3g intensity sum')
    trace.tex(r'I_{\mathrm{sum}}=I_{B_{1g}}+I_{B_{2g}}+I_{B_{3g}}',
              explanation='Add the three calculated intensities at the same scan angle. Each mode keeps its own tensor coefficient.')
    _lab_tex(trace, plot_equation, 'This is the intensity used for the summed polar curve.',
             'Sum of distinct mode intensities', analytical='intensity')
    mathematics = trace.markdown(False)
    derivation.update(markdown=mathematics, mathematics_markdown=mathematics,
        explained_markdown=trace.markdown(True), symbol_legend=calculation_symbol_legend(trace.entries),
        reference_ids=calculation_reference_ids(trace.entries))
    derivation['finals'].append(dict(channel=WEB_BG_SUM, variable=variable, expression=expression,
        substituted=plot_expression, summary=symbolic_intensity_summary(records), plot_equation=plot_equation))


def web_result(run, derivation, figures):
    rows=[]
    for name,item in run['display_channels'].items():
        rows.append(dict(name=name,kind=item['kind'],component=item['component'],summary=item['summary'],
            points=item['curve'],optics=item['optical']['kind'],
            scale=channel_display_scales(run)[item['normalization_group']] if run['config'].get('normalize') else 1))
    tex=paper_intensity_latex(run,derivation)
    states={name:{key:value for key,value in profile.items() if key not in ['effective_incident','effective_detection','return_optics']}
            for name,profile in run['physics']['optical_states'].items()}
    frame=None
    if run['geometry'] is not None:
        g=run['geometry'];T=g['T']
        frame=dict(T=numeric(T).real,T_inverse=numeric(T.T).real,
            determinant=float(sp.N(T.det())),orthogonality_error=float(np.max(np.abs(numeric(T.T*T)-np.eye(3)))),
            lattice=sp.latex(g['L']),tensor_frame=sp.latex(T),notes=g.get('notes',[]))
    return dict(version=AUDIT_VERSION,case=run['config']['case_label'],
        configuration=web_form(run['config']),channels=rows,
        angles=np.rad2deg(run['angles']),scan_label=run['scan_label'],scan_basis=run['optical']['scan_basis'],
        figures=[web_figure_view(name,figure) for name,figure in figures],
        equations=derivation['entries'],equation_count=sum(x['kind']=='equation' for x in derivation['entries']),
        input_review=web_input_review_view(prepare_input_review(run['config'])),
        analytical_intensity=[dict(channel=row['channel'],
            symbolic='I('+raman_latex(row['variable'])+')='+raman_latex(row['expression']),
            numerical=row['plot_equation'] if 'plot_equation' in row else
                'I('+raman_latex(row['variable'])+')='+raman_latex(row['substituted']))
            for row in derivation['finals']],
        complete_mode_intensity=[dict(channel=row['channel'],source_mode=row['source_mode'],
            symbolic='I('+raman_latex(row['variable'])+')='+raman_latex(row['expression']),
            numerical='I('+raman_latex(row['variable'])+')='+raman_latex(row['substituted']))
            for row in derivation.get('complete_finals',[])],
        symbol_legend=derivation['symbol_legend'],derivation_reference_ids=derivation['reference_ids'],
        derivation_references=DERIVATION_REFERENCES,
        latex=tex,csv=csv_from_curves(run['angles'],run['display_curves'],'theta_deg' if run['optical']['scan_basis']=='SECOND' else 'alpha_deg'),
        checks=matching_protocol_audit(run),protocols=protocol_state_comparison(),states=states,
        interference=[dict(mode=name,maximum_cross_term=float(np.max(np.abs(item['interference']))),
            absolute_error=item.get('absolute_difference_from_selected'),roundoff_bound=item.get('power_roundoff_bound'))
            for name,item in run['physics']['interference'].items()],
        frame=frame,style=run['style'],assumptions=run['assumptions'],policy=run['presentation_policy'],
        circular=run.get('circular'),checking_report=run["checking_procedures"])


def web_calculate(input_json):
    data=json.loads(input_json)
    cfg=web_configuration(data)
    web_progress('Calculating the rotated tensor and intensity…')
    run=calculate_general(cfg)
    web_progress('Preparing the equations…')
    derivation=detailed_calculation(run)
    web_include_ag_sum(run, derivation)
    web_include_bg_sum(run, derivation)
    web_progress('Checking the result…')
    run["checking_procedures"]=checking_procedures_for_run(run)
    web_progress('Drawing the figures…')
    figures=publication_figures(run)
    if cfg.get('show_geometry'):
        frame=publication_orientation(run)
        if frame is not None:figures.append(('measurement_frame',frame))
    for _,figure in WEB_STATE['figures']:plt.close(figure)
    WEB_STATE.update(run=run,derivation=derivation,figures=figures)
    result=web_result(run,derivation,figures)
    for _,figure in figures:plt.close(figure)
    return web_json(result)


def web_export():
    if WEB_STATE['run'] is None:raise ValueError('Calculate the current inputs before downloading results.')
    web_progress('Exporting raw data, full mathematics and PDF/SVG/600-dpi PNG figures…')
    validation=WEB_STATE["validation"] or dict(
        status="full suite not run",scope="Current-run checks are separate from the complete reference suite.",
        checks=matching_protocol_audit(WEB_STATE['run']))
    run=WEB_STATE['run']
    archive=make_general_archive(run,WEB_STATE['figures'],WEB_STATE['derivation'],
        validation,WEB_STATE['comparisons'])
    if WEB_AG_SUM not in run['display_curves']:
        return archive
    # The notebook archive description predates the website-only sum option.
    output=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(archive)) as original, zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as updated:
        for entry in original.infolist():
            contents=original.read(entry)
            if entry.filename=='README.txt':
                contents=contents.replace(
                    b'They are not summed in this file or in the main plots.',
                    b'Ag (xx + yy + zz) sums their intensities at every angle using the supplied slide convention.')
            updated.writestr(entry,contents)
    return output.getvalue()


def web_download_figure(index, extension):
    if extension not in ['png','pdf','svg']:raise ValueError('Choose PNG, PDF or SVG.')
    if not isinstance(index,int) or not 0<=index<len(WEB_STATE['figures']):raise ValueError('Select a calculated figure.')
    name,figure=WEB_STATE['figures'][index]
    output=io.BytesIO();figure.savefig(output,format=extension,dpi=600,bbox_inches='tight',transparent=True)
    return output.getvalue()


def web_validate():
    web_progress('Checking tensor symmetry, complex amplitudes, reference equations and numerical limits…')
    first=run_self_checks()
    web_progress('Checking all point groups and general optical profiles…')
    second=validate_general_upgrade()+validate_optical_method_guide()
    web_progress('Running QWP source reference checking procedures and recording their purposes and residuals…')
    reference=validate_optical_reference()
    analytical=reference_analytic_report()
    report=dict(status=reference["status"],version=AUDIT_VERSION,checks=first+second,
                optical_reference=reference,analytical_reference=analytical)
    report["checks"].append(f"New-san reference: {analytical['passed']}/{analytical['total']} analytical equation checks pass.")
    WEB_STATE["validation"]=report
    return web_json(report)


def web_add_comparison():
    if WEB_STATE['run'] is None:raise ValueError('Calculate a case first.')
    if len(WEB_STATE['comparisons'])>=6:raise ValueError('Six snapshots are already saved. Clear comparisons to start a new set.')
    WEB_STATE['comparisons'].append(copy.deepcopy(WEB_STATE['run']))
    return web_json([dict(label=run['config']['case_label'],optics=run['config']['optics'],channels=list(run['display_channels']))
                     for run in WEB_STATE['comparisons']])


def web_clear_comparisons():
    WEB_STATE['comparisons']=[]
    return '[]'


def web_compare(channel, normalized):
    figure=publication_comparison(WEB_STATE['comparisons'],channel,normalized)
    try:return web_json(web_figure_view('comparison',figure))
    finally:plt.close(figure)


def web_benchmark(magnitude, points):
    web_progress('Calculating and independently checking all 18 silicon reference cases…')
    study=calculate_cubic_fig1(magnitude,points)
    checks=validate_cubic_fig1(study)
    figure=publication_cubic_figure(study)
    try:view=web_figure_view('silicon_six_surfaces',figure)
    finally:plt.close(figure)
    WEB_STATE['benchmark']=study
    return web_json(dict(status='passed',checks=checks,figure=view,
        cases=[dict(protocol=protocol,k=k,config=web_form(run['config']))
               for protocol,runs in study['runs'].items() for k,run in enumerate(runs)]))


def web_export_benchmark():
    if WEB_STATE['benchmark'] is None:raise ValueError('Calculate the silicon benchmark first.')
    study=WEB_STATE['benchmark']
    return make_cubic_origin_archive(study,dict(status='passed',checks=validate_cubic_fig1(study)))

# Three public calculation models. Older helper functions are retained only for
# reference checking, not as selectable models.
_lab_web_form = web_form
def web_form(cfg):
    result=_lab_web_form(cfg)
    result["framework"]=framework_for(cfg)
    return result

_lab_web_configuration = web_configuration
def web_configuration(data):
    cfg=_lab_web_configuration(data)
    cfg["framework"]=framework_for(data)
    if data.get("show_ag_sum",data.get("show_full_ag")) is True and cfg.get("point_group")=="D2h" and "Ag" in cfg["modes"]:
        cfg["show_ag_sum"]=True
    if data.get("show_bg_sum") is True and cfg.get("point_group") == "D2h" and set(WEB_BG_MODES).issubset(cfg["modes"]):
        cfg["show_bg_sum"] = True
    return prepare_framework_config(cfg)

_lab_web_catalog = web_catalog
def web_catalog():
    catalog=_lab_web_catalog()
    catalog["profiles"]=LAB_PROFILE_LABELS
    catalog["optical_guide"]={k:v for k,v in catalog["optical_guide"].items() if k in LAB_PROFILE_LABELS}
    catalog["frameworks"]={key:{**value,"config":web_form(framework_config(key))} for key,value in FRAMEWORKS.items()}
    catalog["examples"]={name:dict(label=FRAMEWORKS[key]["label"],config=web_form(framework_config(key)))
        for name,key in [("SLIDE","USER_PPT"),("SI_500","NEW_SAN"),("QWP_2D","DR_KUMAR")]}
    catalog["default_example"]="SI_500"
    return catalog
