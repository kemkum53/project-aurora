# Adds the home screen widget (AuroraWidget, a WidgetKit extension) to Runner.xcodeproj and moves the bundle id and
# signing team to Aurora.xcconfig. Run once on a Mac (CocoaPods brings the xcodeproj gem): ruby add_widget_target.rb
# Idempotent: does nothing when the target is there.

require 'xcodeproj'

proj = Xcodeproj::Project.open(File.join(__dir__, 'Runner.xcodeproj'))
if proj.targets.any? { |t| t.name == 'AuroraWidget' }
  puts 'AuroraWidget is already there'
  exit
end
runner = proj.targets.find { |t| t.name == 'Runner' }
tests = proj.targets.find { |t| t.name == 'RunnerTests' }

# the identity for every target, from Aurora.xcconfig (+ AuroraLocal.xcconfig per Mac)
xc = proj.main_group.new_file('Aurora.xcconfig')
proj.build_configurations.each { |c| c.base_configuration_reference = xc }
runner.build_configurations.each do |c|
  c.build_settings['PRODUCT_BUNDLE_IDENTIFIER'] = '$(AURORA_BUNDLE_ID)'
  c.build_settings['CODE_SIGN_ENTITLEMENTS'] = 'Runner/Runner.entitlements'
  c.build_settings.delete('DEVELOPMENT_TEAM')
end
tests&.build_configurations&.each do |c|
  c.build_settings['PRODUCT_BUNDLE_IDENTIFIER'] = '$(AURORA_BUNDLE_ID).RunnerTests'
  c.build_settings.delete('DEVELOPMENT_TEAM')
end

rgroup = proj.main_group['Runner']
intent = rgroup.new_file('AuroraIntent.swift')
rgroup.new_file('Runner.entitlements')
runner.add_file_references([intent])

widget = proj.new_target(:app_extension, 'AuroraWidget', :ios, '17.0')
wgroup = proj.main_group.new_group('AuroraWidget', 'AuroraWidget')
swift = wgroup.new_file('AuroraWidget.swift')
assets = wgroup.new_file('Assets.xcassets')
wgroup.new_file('Info.plist')
wgroup.new_file('AuroraWidget.entitlements')
widget.add_file_references([swift, intent])
widget.resources_build_phase.add_file_reference(assets)
widget.add_system_framework(%w[WidgetKit SwiftUI AppIntents])
widget.build_configurations.each do |c|
  s = c.build_settings
  s['PRODUCT_BUNDLE_IDENTIFIER'] = '$(AURORA_BUNDLE_ID).AuroraWidget'
  s['PRODUCT_NAME'] = '$(TARGET_NAME)'
  s['INFOPLIST_FILE'] = 'AuroraWidget/Info.plist'
  s['CODE_SIGN_ENTITLEMENTS'] = 'AuroraWidget/AuroraWidget.entitlements'
  s['CODE_SIGN_STYLE'] = 'Automatic'
  s['SWIFT_VERSION'] = '5.0'
  s['IPHONEOS_DEPLOYMENT_TARGET'] = '17.0'
  s['TARGETED_DEVICE_FAMILY'] = '1,2'
  s['SKIP_INSTALL'] = 'YES'
  s['GENERATE_INFOPLIST_FILE'] = 'NO'
  s['LD_RUNPATH_SEARCH_PATHS'] = ['$(inherited)', '@executable_path/Frameworks', '@executable_path/../../Frameworks']
  s['SWIFT_EMIT_LOC_STRINGS'] = 'YES'
end
# the project has a Profile configuration the new target lacks: copy Release
unless widget.build_configurations.any? { |c| c.name == 'Profile' }
  rel = widget.build_configurations.find { |c| c.name == 'Release' }
  prof = proj.new(Xcodeproj::Project::Object::XCBuildConfiguration)
  prof.name = 'Profile'
  prof.build_settings = rel.build_settings.dup
  widget.build_configuration_list.build_configurations << prof
end

# embedded into the app, before Flutter's "Thin Binary" script (else Xcode finds a dependency cycle)
embed = runner.new_copy_files_build_phase('Embed Foundation Extensions')
embed.symbol_dst_subfolder_spec = :plug_ins
bf = embed.add_file_reference(widget.product_reference)
bf.settings = { 'ATTRIBUTES' => ['RemoveHeadersOnCopy'] }
runner.build_phases.delete(embed)
thin = runner.build_phases.index { |p| p.respond_to?(:name) && p.name == 'Thin Binary' } || runner.build_phases.size
runner.build_phases.insert(thin, embed)
runner.add_dependency(widget)

proj.save
puts 'AuroraWidget added'
